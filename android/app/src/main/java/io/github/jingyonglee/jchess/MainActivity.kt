package io.github.jingyonglee.jchess

import android.Manifest
import android.annotation.SuppressLint
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothManager
import android.content.ActivityNotFoundException
import android.content.BroadcastReceiver
import android.content.ClipData
import android.content.ClipboardManager
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.graphics.Color
import android.media.AudioManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.system.Os
import android.util.Log
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.KeyEvent
import android.view.KeyboardShortcutGroup
import android.view.Menu
import android.view.MotionEvent
import android.view.View
import android.view.WindowManager
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.content.ContextCompat
import androidx.core.view.WindowCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import androidx.window.layout.WindowInfoTracker
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.nio.charset.StandardCharsets
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicLong
import kotlinx.coroutines.launch
import org.bloodlang.ui.BloodView
import org.json.JSONObject

class MainActivity : ComponentActivity() {
    private var bloodView: BloodView? = null
    private var foldWindowBridge: FoldWindowBridge? = null
    private var pendingHostConfigPayload: ByteArray? = null
    private var hostEffectDispatcher: HostEffectDispatcher? = null
    private var engineHost: EngineProcessHost? = null
    private var maia2WeightManager: Maia2WeightManager? = null
    private var maia2Engine: Maia2InferenceEngine? = null
    private var bleTransport: BleChessTransport? = null
    private var chessComClient: ChessComPubApiClient? = null
    private val ipcPayloadSeq = AtomicLong(0L)
    private var pendingExportPgn: String = ""
    private var pendingBleAction: String? = null
    private val btStateReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            if (intent.action == BluetoothAdapter.ACTION_STATE_CHANGED) {
                val st = intent.getIntExtra(BluetoothAdapter.EXTRA_STATE, BluetoothAdapter.ERROR)
                if (st == BluetoothAdapter.STATE_OFF || st == BluetoothAdapter.STATE_TURNING_OFF) {
                    bleTransport?.onBluetoothStateOff()
                }
                reportBlePreflight()
            }
        }
    }
    private val btEnableLauncher = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) {
        reportBlePreflight()
    }
    private val maia2Executor = Executors.newSingleThreadExecutor { r ->
        Thread(r, "jchess-maia2-ort").apply { isDaemon = true }
    }
    private var activePkce: LichessOAuthHelper.PkceSession? = null
    private var pendingIconKey: String? = null
    private var lastPushedNetStatus: String = ""
    private var networkCallback: android.net.ConnectivityManager.NetworkCallback? = null
    private val lc0DownloadCancelled = java.util.concurrent.atomic.AtomicBoolean(false)
    @Volatile private var lc0DownloadConn: java.net.HttpURLConnection? = null
    @Volatile private var maia2DownloadFuture: java.util.concurrent.Future<*>? = null
    @Volatile private var lichessToken: String? = null
    private val mastersCache = object : LinkedHashMap<String, String>(64, 0.75f, true) {
        override fun removeEldestEntry(eldest: MutableMap.MutableEntry<String, String>?): Boolean = size > 64
    }

    private val openPgnLauncher = registerForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri == null) return@registerForActivityResult
        try {
            val text = contentResolver.openInputStream(uri)?.bufferedReader(StandardCharsets.UTF_8)?.readText()?.trim().orEmpty()
            if (text.isNotEmpty()) {
                feedClipTextUnbounded(text)
                Toast.makeText(this, "Imported PGN file", Toast.LENGTH_SHORT).show()
            }
        } catch (_: Exception) {
            Toast.makeText(this, "Could not read PGN file", Toast.LENGTH_SHORT).show()
        }
    }

    private val exportPgnLauncher = registerForActivityResult(ActivityResultContracts.CreateDocument("application/x-chess-pgn")) { uri ->
        if (uri == null) return@registerForActivityResult
        try {
            contentResolver.openOutputStream(uri)?.use { out ->
                out.write(pendingExportPgn.toByteArray(StandardCharsets.UTF_8))
            }
            Toast.makeText(this, "Exported PGN file", Toast.LENGTH_SHORT).show()
        } catch (_: Exception) {
            Toast.makeText(this, "Could not save PGN file", Toast.LENGTH_SHORT).show()
        }
    }

    private val blePermLauncher = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { grants ->
        val action = pendingBleAction
        pendingBleAction = null
        if (grants.values.all { it }) {
            reportBlePreflight()
            if (action != null && action != "REQ_PERM") {
                dispatchBleCmd(action)
            }
        } else {
            feedClipText("BLE_PREFLIGHT|PERM".toByteArray(StandardCharsets.UTF_8))
            feedClipText("BLE_STATUS|Bluetooth permission denied".toByteArray(StandardCharsets.UTF_8))
        }
    }

    private val launcherAliases = mapOf(
        "green" to "io.github.jingyonglee.jchess.MainActivityGreen",
        "ruby" to "io.github.jingyonglee.jchess.MainActivityRuby",
        "slate" to "io.github.jingyonglee.jchess.MainActivitySlate",
        "walnut" to "io.github.jingyonglee.jchess.MainActivityWalnut",
        "indigo" to "io.github.jingyonglee.jchess.MainActivityIndigo",
        "porcelain" to "io.github.jingyonglee.jchess.MainActivityPorcelain",
    )

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        if (!packageManager.hasSystemFeature(PackageManager.FEATURE_VULKAN_HARDWARE_VERSION, 0x00401000)) {
            showVulkanUnsupportedView()
            return
        }
        volumeControlStream = AudioManager.STREAM_MUSIC
        SoundPlayer.init(this)
        ContextCompat.registerReceiver(
            this,
            btStateReceiver,
            IntentFilter(BluetoothAdapter.ACTION_STATE_CHANGED),
            ContextCompat.RECEIVER_NOT_EXPORTED,
        )

        val dbPath = File(filesDir, "jchess.db").absolutePath
        val openingsFile = extractAssetIfMissing("openings/names.tsv", File(filesDir, "openings/names.tsv"))
        extractAssetTree("pieces", File(filesDir, "pieces"))
        val stockfishPath = File(applicationInfo.nativeLibraryDir, "libstockfish.so").absolutePath
        val patriciaPath = File(applicationInfo.nativeLibraryDir, "libpatricia.so").absolutePath
        val berserkPath = File(applicationInfo.nativeLibraryDir, "libberserk.so").absolutePath
        val plentyPath = File(applicationInfo.nativeLibraryDir, "libplentychess.so").absolutePath
        val lc0Path = File(applicationInfo.nativeLibraryDir, "liblc0.so").absolutePath
        val engineMap = buildMap {
            if (File(stockfishPath).exists()) put("stockfish", stockfishPath)
            if (File(patriciaPath).exists()) put("patricia", patriciaPath)
            if (File(berserkPath).exists()) put("berserk", berserkPath)
            if (File(plentyPath).exists()) put("plentychess", plentyPath)
            if (File(lc0Path).exists()) put("lc0", lc0Path)
        }

        val syzygyDir = File(filesDir, "syzygy").apply { mkdirs() }
        val syzygyCount = syzygyDir.listFiles { f ->
            f.isFile && (f.name.endsWith(".rtbw") || f.name.endsWith(".rtbz"))
        }?.size ?: 0

        Os.setenv("JCHESS_DB_PATH", dbPath, true)
        Os.setenv("JCHESS_ASSETS_DIR", filesDir.absolutePath, true)
        Os.setenv("JCHESS_SYZYGY_PATH", syzygyDir.absolutePath, true)
        Os.setenv("JCHESS_SYZYGY_COUNT", syzygyCount.toString(), true)
        val initialLocaleTag = resources.configuration.locales.get(0)?.toLanguageTag() ?: "en"
        Os.setenv("JCHESS_SYSTEM_LOCALE", initialLocaleTag, true)
        Os.setenv("JCHESS_INCLUDE_BUILD_INFO", if (BuildConfig.INCLUDE_BUILD_INFO) "1" else "0", true)
        Os.setenv("JCHESS_BUILD_COMMIT_SHA", if (BuildConfig.INCLUDE_BUILD_INFO) BuildConfig.BUILD_COMMIT_SHA else "", true)
        Os.setenv("JCHESS_BUILD_TIMESTAMP_UTC", if (BuildConfig.INCLUDE_BUILD_INFO) BuildConfig.BUILD_TIMESTAMP_UTC else "", true)
        if (openingsFile != null) {
            Os.setenv("JCHESS_OPENINGS_PATH", openingsFile.absolutePath, true)
        }
        if (File(stockfishPath).exists()) {
            Os.setenv("JCHESS_ENGINE_PATH", stockfishPath, true)
        }
        val isDebuggable = BuildConfig.DEBUG &&
            (applicationInfo.flags and android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE) != 0
        var vrtDisableEngine = false
        var vrtStateExtra = ""
        var vrtLaunchId = "boot"
        if (isDebuggable) {
            Os.setenv("JCHESS_RELEASE_BUILD", "0", true)
            val invExtra = intent?.getStringExtra("dev_invariants")
            val invMode = invExtra?.takeIf { it.isNotBlank() } ?: "log"
            Os.setenv("JCHESS_DEV_INVARIANTS", invMode, true)
            val alertExtra = intent?.getStringExtra("dev_alerts")
            val alertMode = alertExtra?.takeIf { it.isNotBlank() } ?: "off"
            Os.setenv("JCHESS_DEV_ALERTS", alertMode, true)
            vrtStateExtra = intent?.getStringExtra("vrt_state")?.trim().orEmpty()
            vrtLaunchId = intent?.getStringExtra("vrt_launch_id")?.trim().orEmpty().ifEmpty { "boot" }
            Os.setenv("JCHESS_VRT_STATE", vrtStateExtra, true)
            vrtDisableEngine = intent?.getBooleanExtra("vrt_disable_engine", false) == true
        } else {
            // Hard release gate: explicitly force both dev axes and VRT presets OFF in release builds.
            Os.setenv("JCHESS_RELEASE_BUILD", "1", true)
            Os.setenv("JCHESS_DEV_INVARIANTS", "off", true)
            Os.setenv("JCHESS_DEV_ALERTS", "off", true)
            Os.setenv("JCHESS_VRT_STATE", "", true)
        }
        verifyExtractedPieceAssets(File(filesDir, "pieces/regent"))

        System.loadLibrary("jchess")
        EngineProcessHost.nativeSetBuildInfo(
            !isDebuggable,
            BuildConfig.INCLUDE_BUILD_INFO,
            (if (BuildConfig.INCLUDE_BUILD_INFO) BuildConfig.BUILD_COMMIT_SHA else "").toByteArray(StandardCharsets.UTF_8),
            (if (BuildConfig.INCLUDE_BUILD_INFO) BuildConfig.BUILD_TIMESTAMP_UTC else "").toByteArray(StandardCharsets.UTF_8),
        )
        val view = BloodView(this, BloodView.Blending.SRGB)
        view.id = R.id.blood_surface
        val savedIcon = getSharedPreferences("jchess_brand", Context.MODE_PRIVATE)
            .getString("active_launcher_icon", "green")
        val isLightBars = savedIcon == "porcelain"
        view.setDarkStatusBarIcons(isLightBars)
        WindowCompat.getInsetsController(window, view).apply {
            isAppearanceLightStatusBars = isLightBars
            isAppearanceLightNavigationBars = isLightBars
        }
        bloodView = view

        val foldBridge = FoldWindowBridge(this, view)
        foldWindowBridge = foldBridge
        foldBridge.attachInsetsListener(view)
        val cfgStr = "v1|${filesDir.absolutePath}|${if (isDebuggable) "1" else "0"}|$vrtStateExtra|$vrtLaunchId"
        pendingHostConfigPayload = cfgStr.toByteArray(StandardCharsets.UTF_8)
        // Register attach listener BEFORE setContentView so postEvent runs as soon as BloodView attaches
        // and cleanly re-delivers config + fold geometry on reattach.
        view.addOnAttachStateChangeListener(object : View.OnAttachStateChangeListener {
            override fun onViewAttachedToWindow(v: View) {
                deliverPendingHostConfig(view)
                foldBridge.pushCurrent(force = true)
            }

            override fun onViewDetachedFromWindow(v: View) {}
        })
        setContentView(view)

        lifecycleScope.launch {
            repeatOnLifecycle(Lifecycle.State.STARTED) {
                WindowInfoTracker.getOrCreate(this@MainActivity)
                    .windowLayoutInfo(this@MainActivity)
                    .collect { info ->
                        foldBridge.onWindowLayoutInfo(info)
                    }
            }
        }

        // Always-on Host Effect Dispatcher (clipboard, OAuth, BLE, downloads, SFX) —
        // decoupled from UCI engine binary availability or stdin pipe health.
        hostEffectDispatcher = HostEffectDispatcher { req ->
            runOnUiThread { handleHostEffect(req) }
        }.also { it.start() }

        if (engineMap.isNotEmpty() && !vrtDisableEngine) {
            engineHost = EngineProcessHost(
                enginePaths = engineMap,
                onLifecycleWake = { runOnUiThread { bloodView?.requestFrame() } },
            ).also { it.start() }
        }

        val runtime = (application as JchessApplication).runtime
        val wm = runtime.maia2WeightManager
        maia2WeightManager = wm
        maia2Engine = runtime.maia2Engine
        if (wm.isInstalled()) {
            feedClipText("MAIA2_READY".toByteArray(StandardCharsets.UTF_8))
        }
        val lc0Net = File(File(filesDir, "lc0"), "t1-256x10-distilled-swa-2432500.pb.gz")
        if (lc0Net.exists() && lc0Net.length() > 100_000L) {
            feedClipText("LC0_READY|${lc0Net.absolutePath}".toByteArray(StandardCharsets.UTF_8))
        }
        val lPrefs = getSharedPreferences("jchess_lichess", Context.MODE_PRIVATE)
        val savedTok = lPrefs.getString("access_token", null)
        lichessToken = savedTok
        if (!savedTok.isNullOrEmpty()) {
            val uname = lPrefs.getString("username", "").orEmpty().trim()
            val disp = uname.ifEmpty { "Connected" }
            feedClipText("LICHESS_AUTH|$disp".toByteArray(StandardCharsets.UTF_8))
            if (uname.isEmpty() || uname.equals("Connected", ignoreCase = true)) {
                maia2Executor.execute {
                    val realUser = LichessOAuthHelper.fetchUsername(savedTok).trim()
                    if (realUser.isNotEmpty() && !realUser.equals("Connected", ignoreCase = true)) {
                        lPrefs.edit().putString("username", realUser).apply()
                        feedClipText("LICHESS_AUTH|$realUser".toByteArray(StandardCharsets.UTF_8))
                    }
                }
            }
        }
        bleTransport = BleChessTransport(this) { ev ->
            feedClipText(ev.toByteArray(StandardCharsets.UTF_8))
        }
        chessComClient = ChessComPubApiClient(cacheDir)
    }

    private fun showVulkanUnsupportedView() {
        val density = resources.displayMetrics.density
        val pad = (24 * density).toInt()
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setBackgroundColor(Color.parseColor("#0D1117"))
            setPadding(pad, pad, pad, pad)
        }
        val title = TextView(this).apply {
            text = getString(R.string.vulkan_required_title)
            textSize = 20f
            setTextColor(Color.parseColor("#F0F6FC"))
            gravity = Gravity.CENTER
        }
        val body = TextView(this).apply {
            text = getString(R.string.vulkan_required_body)
            textSize = 14f
            setTextColor(Color.parseColor("#9BA3AE"))
            gravity = Gravity.CENTER
            setPadding(0, (12 * density).toInt(), 0, (20 * density).toInt())
        }
        val closeBtn = Button(this).apply {
            text = getString(R.string.close_button)
            setOnClickListener { finish() }
        }
        root.addView(title)
        root.addView(body)
        root.addView(closeBtn)
        setContentView(root)
    }

    private fun feedClipText(bytes: ByteArray) {
        EngineProcessHost.nativeFeedClipText(bytes)
        runOnUiThread { bloodView?.requestFrame() }
    }

    private fun feedClipTextUnbounded(text: String) {
        val bytes = text.toByteArray(StandardCharsets.UTF_8)
        if (bytes.size < 1800) {
            feedClipText(bytes)
            return
        }
        try {
            val ipcDir = File(cacheDir, "ipc").apply { mkdirs() }
            val file = File(ipcDir, "p_${ipcPayloadSeq.incrementAndGet()}.txt")
            file.writeBytes(bytes)
            feedClipText("FILE_PAYLOAD|${file.absolutePath}".toByteArray(StandardCharsets.UTF_8))
        } catch (_: Exception) {
            feedClipText(bytes)
        }
    }

    private fun handleHostEffect(req: String) {
        if (req == "PASTE") {
            val cm = getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager ?: return
            val clip = cm.primaryClip
            val text = if (clip != null && clip.itemCount > 0) {
                clip.getItemAt(0).coerceToText(this)?.toString()?.trim().orEmpty()
            } else {
                ""
            }
            if (text.isNotEmpty()) {
                when (val kind = ClipboardClassifier.classify(text)) {
                    is ClipboardKind.LichessStudy -> fetchLichessStudyPgnAsync(kind.studyId8, kind.chapterId8)
                    is ClipboardKind.LichessGame -> fetchPublicLichessGameAsync(kind.gameId8)
                    is ClipboardKind.ChessComGameLink -> feedClipTextUnbounded("CLIP_ERR|CHESSCOM_LINK")
                    is ClipboardKind.InvalidLink -> feedClipTextUnbounded("CLIP_ERR|INVALID")
                    is ClipboardKind.RawNotation -> {
                        if (kind.text.isNotEmpty()) {
                            feedClipTextUnbounded("CLIP_IN|${kind.text}")
                        }
                    }
                }
            } else {
                Toast.makeText(this, "Clipboard is empty", Toast.LENGTH_SHORT).show()
            }
        } else if (req.startsWith("COPY:")) {
            val cm = getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager ?: return
            val fen = req.removePrefix("COPY:")
            cm.setPrimaryClip(ClipData.newPlainText("jchess FEN", fen))
            Toast.makeText(this, "FEN copied", Toast.LENGTH_SHORT).show()
        } else if (req.startsWith("COPY_PGN:")) {
            val cm = getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager ?: return
            val pgn = req.removePrefix("COPY_PGN:")
            cm.setPrimaryClip(ClipData.newPlainText("jchess PGN", pgn))
            Toast.makeText(this, "PGN copied", Toast.LENGTH_SHORT).show()
        } else if (req.startsWith("COPY_BUILD_INFO:")) {
            val cm = getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager ?: return
            val info = req.removePrefix("COPY_BUILD_INFO:")
            cm.setPrimaryClip(ClipData.newPlainText("jchess Build Info", info))
            Toast.makeText(this, "Build info copied", Toast.LENGTH_SHORT).show()
        } else if (req.startsWith("EXPORT_PNG|")) {
            val parts = req.split("|", limit = 5)
            if (parts.size >= 5) {
                val themeId = parts[1]
                val pieceTheme = parts[2]
                val flipped = parts[3] == "1"
                val fen = parts[4]
                val assetsDir = filesDir.absolutePath
                Toast.makeText(this, "Rendering PNG...", Toast.LENGTH_SHORT).show()
                maia2Executor.execute {
                    try {
                        val file = BoardExportHelper.exportPng(this, fen, themeId, pieceTheme, flipped, assetsDir)
                        if (file != null) {
                            runOnUiThread { BoardExportHelper.launchShareIntent(this, file, "image/png", "Share Chess Position (PNG)") }
                        } else {
                            runOnUiThread { Toast.makeText(this, "PNG export failed", Toast.LENGTH_SHORT).show() }
                        }
                    } catch (_: Exception) {
                        runOnUiThread { Toast.makeText(this, "PNG export failed", Toast.LENGTH_SHORT).show() }
                    }
                }
            }
        } else if (req.startsWith("EXPORT_GIF|")) {
            val parts = req.split("|", limit = 5)
            if (parts.size >= 5) {
                val themeId = parts[1]
                val pieceTheme = parts[2]
                val flipped = parts[3] == "1"
                val fensCsv = parts[4]
                val frameCount = fensCsv.split(";;").count { it.isNotBlank() }
                val assetsDir = filesDir.absolutePath
                if (frameCount > 0) {
                    Toast.makeText(this, "Encoding animated GIF ($frameCount frames)...", Toast.LENGTH_SHORT).show()
                    maia2Executor.execute {
                        try {
                            val file = BoardExportHelper.exportGif(this, fensCsv, themeId, pieceTheme, flipped, assetsDir)
                            if (file != null) {
                                runOnUiThread { BoardExportHelper.launchShareIntent(this, file, "image/gif", "Share Chess Game (GIF)") }
                            } else {
                                runOnUiThread { Toast.makeText(this, "GIF export failed", Toast.LENGTH_SHORT).show() }
                            }
                        } catch (_: Exception) {
                            runOnUiThread { Toast.makeText(this, "GIF export failed", Toast.LENGTH_SHORT).show() }
                        }
                    }
                }
            }
        } else if (req.startsWith("TABLEBASE:")) {
            val fen = req.removePrefix("TABLEBASE:")
            fetchTablebaseAsync(fen)
        } else if (req == "OAUTH") {
            val pkce = LichessOAuthHelper.createPkceSession()
            activePkce = pkce
            LichessOAuthHelper.launchBrowserAuth(this, pkce)
        } else if (req == "OPEN_GITHUB") {
            try {
                startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://github.com/JingYongLee/jchess")))
            } catch (_: ActivityNotFoundException) {
            }
        } else if (req == "REFRESH_NET") {
            pushNetworkStatus(force = true)
        } else if (req.startsWith("MASTERS|")) {
            val parts = req.split("|", limit = 3)
            if (parts.size >= 3) {
                fetchExplorerAsync("masters", parts[2], parts[1].toLongOrNull() ?: 0L)
            }
        } else if (req.startsWith("MASTERS:")) {
            val fen = req.removePrefix("MASTERS:")
            fetchExplorerAsync("masters", fen, 0L)
        } else if (req.startsWith("EXPLORER_LICHESS|")) {
            val parts = req.split("|", limit = 3)
            if (parts.size >= 3) {
                fetchExplorerAsync("lichess", parts[2], parts[1].toLongOrNull() ?: 0L)
            }
        } else if (req.startsWith("EXPLORER_LICHESS:")) {
            val fen = req.removePrefix("EXPLORER_LICHESS:")
            fetchExplorerAsync("lichess", fen, 0L)
        } else if (req.startsWith("PLAYER_EXPLORER|")) {
            val parts = req.split("|", limit = 5)
            if (parts.size >= 5) {
                val gen = parts[1].toLongOrNull() ?: 0L
                fetchPlayerExplorerAsync(parts[2].trim(), parts[3].trim(), parts[4].trim(), gen)
            } else if (parts.size >= 4) {
                fetchPlayerExplorerAsync(parts[1].trim(), parts[2].trim(), parts[3].trim(), 0L)
            }
        } else if (req.startsWith("CLOUD_EVAL:")) {
            val fen = req.removePrefix("CLOUD_EVAL:")
            fetchCloudEvalAsync(fen)
        } else if (req.startsWith("LOAD_MASTER_GAME:")) {
            val gid = req.removePrefix("LOAD_MASTER_GAME:").trim()
            if (gid.isNotEmpty()) {
                fetchPublicLichessGameAsync(gid)
            }
        } else if (req.startsWith("CHESSCOM_ARCHIVES:")) {
            val user = req.removePrefix("CHESSCOM_ARCHIVES:").trim()
            chessComClient?.fetchArchivesAsync(user) { payload ->
                feedClipTextUnbounded(payload)
            }
        } else if (req.startsWith("CHESSCOM_GAMES|")) {
            val parts = req.split("|", limit = 3)
            if (parts.size >= 3) {
                chessComClient?.fetchMonthGamesAsync(parts[1].trim(), parts[2].trim()) { payload ->
                    feedClipTextUnbounded(payload)
                }
            }
        } else if (req == "LICHESS_DISCONNECT") {
            lichessToken = null
            synchronized(mastersCache) { mastersCache.clear() }
            getSharedPreferences("jchess_lichess", Context.MODE_PRIVATE).edit().clear().apply()
            feedClipText("LICHESS_SIGNED_OUT".toByteArray(StandardCharsets.UTF_8))
            Toast.makeText(this, "Disconnected from Lichess", Toast.LENGTH_SHORT).show()
        } else if (req.startsWith("THEME:")) {
            val key = req.removePrefix("THEME:")
            if (launcherAliases.containsKey(key)) {
                pendingIconKey = key
                bloodView?.setDarkStatusBarIcons(key == "porcelain")
            }
        } else if (req == "MAIA2_DL") {
            downloadMaia2Async()
        } else if (req == "LC0_DL") {
            downloadLc0NetworkAsync()
        } else if (req.startsWith("CANCEL_DL:")) {
            val id = req.removePrefix("CANCEL_DL:")
            if (id == "maia2") {
                maia2DownloadFuture?.cancel(true)
                maia2DownloadFuture = null
                feedClipText("MAIA2_ERR|Download cancelled".toByteArray(StandardCharsets.UTF_8))
            } else if (id == "lc0") {
                lc0DownloadCancelled.set(true)
                try { lc0DownloadConn?.disconnect() } catch (_: Exception) {}
                lc0DownloadConn = null
                feedClipText("LC0_ERR".toByteArray(StandardCharsets.UTF_8))
            }
        } else if (req.startsWith("MAIA2_PRED|")) {
            val parts = req.split("|")
            if (parts.size >= 6) {
                val eloSelf = parts[1].toIntOrNull() ?: 1500
                val eloOppo = parts[2].toIntOrNull() ?: eloSelf
                val fen = parts[4]
                val legals = parts[5].split(",").filter { it.isNotEmpty() }
                runMaia2PredictAsync(eloSelf, eloOppo, fen, legals)
            } else if (parts.size >= 4) {
                val elo = parts[1].toIntOrNull() ?: 1500
                val fen = parts[2]
                val legals = parts[3].split(",").filter { it.isNotEmpty() }
                runMaia2PredictAsync(elo, elo, fen, legals)
            }
        } else if (req.startsWith("SFX:")) {
            val raw = req.removePrefix("SFX:")
            val sfxParts = raw.split(":", limit = 2)
            val sfx = sfxParts[0]
            val soundOn = sfxParts.getOrNull(1) != "0"
            if (soundOn) {
                SoundPlayer.play(sfx)
            }
            val haptic = if (sfx == "capture" || sfx == "check" || sfx == "castle" || sfx == "flag_fall") {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) HapticFeedbackConstants.CONFIRM else HapticFeedbackConstants.CONTEXT_CLICK
            } else {
                HapticFeedbackConstants.CLOCK_TICK
            }
            bloodView?.performHapticFeedback(haptic)
        } else if (req == "KEEP_SCREEN:1") {
            window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        } else if (req == "KEEP_SCREEN:0") {
            window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        } else if (req == "SAF_IMPORT") {
            openPgnLauncher.launch(arrayOf("*/*"))
        } else if (req.startsWith("SAF_EXPORT:")) {
            pendingExportPgn = req.removePrefix("SAF_EXPORT:")
            exportPgnLauncher.launch("jchess_game.pgn")
        } else if (req.startsWith("SHARE_PGN:")) {
            val pgn = req.removePrefix("SHARE_PGN:")
            val send = Intent(Intent.ACTION_SEND).apply {
                type = "text/plain"
                putExtra(Intent.EXTRA_SUBJECT, "jchess game (PGN)")
                putExtra(Intent.EXTRA_TEXT, pgn)
            }
            startActivity(Intent.createChooser(send, "Share PGN"))
        } else if (req.startsWith("BLE_CMD:")) {
            val cmd = req.removePrefix("BLE_CMD:")
            ensureBlePermissionsThen(cmd)
        } else if (req.startsWith("BLE_MOVE:")) {
            bleTransport?.sendPacket("BLE_MOVE|${req.removePrefix("BLE_MOVE:")}")
        } else if (req.startsWith("CRASH_CONSENT:")) {
            val parts = req.removePrefix("CRASH_CONSENT:").split(":", limit = 2)
            val enabled = parts.getOrNull(0) == "1"
            val gen = parts.getOrNull(1) ?: "0"
            val active = SentryController.setConsent(applicationContext, enabled)
            feedClipText("CRASH_CONSENT_ACK|${if (active) "1" else "0"}|$gen".toByteArray(Charsets.UTF_8))
        } else if (req.startsWith("DIAG_EVENT:")) {
            val parts = req.removePrefix("DIAG_EVENT:").split(":")
            if (parts.size >= 7) {
                SentryController.emitStructuredDiagnostic(
                    faultCode = parts[0],
                    engineId = parts[1],
                    appVersion = parts[3],
                    buildType = parts[4],
                    moveCount = parts[5].toIntOrNull() ?: 0,
                    errorCode = parts[6].toIntOrNull() ?: 0,
                )
            }
        }
    }

    private fun reportBlePreflight() {
        val hasPerm = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            arrayOf(
                Manifest.permission.BLUETOOTH_SCAN,
                Manifest.permission.BLUETOOTH_CONNECT,
                Manifest.permission.BLUETOOTH_ADVERTISE,
            ).all { ContextCompat.checkSelfPermission(this, it) == PackageManager.PERMISSION_GRANTED }
        } else {
            true
        }
        val btMgr = getSystemService(Context.BLUETOOTH_SERVICE) as? BluetoothManager
        val adapter = btMgr?.adapter
        val status = when {
            !hasPerm -> "BLE_PREFLIGHT|PERM"
            adapter == null || !adapter.isEnabled -> "BLE_PREFLIGHT|BT_OFF"
            else -> "BLE_PREFLIGHT|READY"
        }
        feedClipText(status.toByteArray(StandardCharsets.UTF_8))
    }

    private fun ensureBlePermissionsThen(cmd: String) {
        if (cmd == "DISCONNECT") {
            bleTransport?.stop()
            return
        }
        if (cmd == "CHECK_PREFLIGHT") {
            reportBlePreflight()
            return
        }
        if (cmd == "ENABLE_BT") {
            val intent = Intent(BluetoothAdapter.ACTION_REQUEST_ENABLE)
            btEnableLauncher.launch(intent)
            return
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            val needed = arrayOf(
                Manifest.permission.BLUETOOTH_SCAN,
                Manifest.permission.BLUETOOTH_CONNECT,
                Manifest.permission.BLUETOOTH_ADVERTISE,
            )
            val missing = needed.filter {
                ContextCompat.checkSelfPermission(this, it) != PackageManager.PERMISSION_GRANTED
            }
            if (missing.isNotEmpty()) {
                pendingBleAction = cmd
                blePermLauncher.launch(missing.toTypedArray())
                return
            }
        }
        if (cmd == "REQ_PERM") {
            reportBlePreflight()
            return
        }
        dispatchBleCmd(cmd)
    }

    private fun dispatchBleCmd(cmd: String) {
        val ble = bleTransport ?: return
        when {
            cmd.startsWith("J2:") -> ble.sendPacket(cmd.removePrefix("J2:"))
            cmd.startsWith("HOST:") -> ble.startHost(cmd.removePrefix("HOST:"))
            cmd == "SCAN" -> ble.startScan()
            cmd.startsWith("CONNECT:") -> ble.connectPeer(cmd.removePrefix("CONNECT:").toIntOrNull() ?: 0)
            cmd.startsWith("ACCEPT:") -> ble.sendPacket("BLE_ACCEPT|${cmd.removePrefix("ACCEPT:")}")
            cmd == "DECLINE" -> {
                ble.sendPacket("BLE_DECLINE")
                ble.stop()
            }
            cmd.startsWith("READY:") -> ble.sendPacket("BLE_READY|${cmd.removePrefix("READY:")}")
            cmd == "DRAW_OFFER" -> ble.sendPacket("BLE_DRAW_OFFER")
            cmd == "DRAW_ACCEPT" -> ble.sendPacket("BLE_DRAW_ACCEPT")
            cmd == "DRAW_DECLINE" -> ble.sendPacket("BLE_DRAW_DECLINE")
            cmd == "DRAW_REVOKE" -> ble.sendPacket("BLE_DRAW_REVOKE")
            cmd == "TAKEBACK_REQ" -> ble.sendPacket("BLE_TAKEBACK_REQ")
            cmd == "TAKEBACK_ACCEPT" -> ble.sendPacket("BLE_TAKEBACK_ACCEPT")
            cmd == "RESIGN" -> ble.sendPacket("BLE_RESIGN")
            cmd == "REMATCH" -> ble.sendPacket("BLE_REMATCH")
            cmd == "DISCONNECT" -> ble.stop()
        }
    }

    private fun downloadMaia2Async() {
        val wm = maia2WeightManager ?: return
        Toast.makeText(this, "Downloading Maia-2 ONNX (~89 MB)...", Toast.LENGTH_SHORT).show()
        maia2DownloadFuture = maia2Executor.submit {
            val res = wm.downloadAndVerify()
            maia2DownloadFuture = null
            if (Thread.currentThread().isInterrupted) {
                return@submit
            }
            if (res.isSuccess) {
                feedClipText("MAIA2_READY".toByteArray(StandardCharsets.UTF_8))
                runOnUiThread {
                    Toast.makeText(this, "Maia-2 ONNX ready", Toast.LENGTH_SHORT).show()
                }
            } else {
                val errMsg = res.exceptionOrNull()?.message?.take(80) ?: "Weight download failed"
                feedClipText("MAIA2_ERR|$errMsg".toByteArray(StandardCharsets.UTF_8))
                runOnUiThread {
                    Toast.makeText(this, "Maia-2 download failed", Toast.LENGTH_SHORT).show()
                }
            }
        }
    }

    private val lichessCooldownUntilMs = java.util.concurrent.atomic.AtomicLong(0L)

    private fun readBoundedPgn(conn: HttpURLConnection): String? {
        val maxBytes = 2 * 1024 * 1024
        val buf = java.io.ByteArrayOutputStream()
        val chunk = ByteArray(16384)
        var total = 0
        conn.inputStream.use { inp ->
            while (true) {
                val n = inp.read(chunk)
                if (n <= 0) break
                total += n
                if (total > maxBytes) return null
                buf.write(chunk, 0, n)
            }
        }
        val text = buf.toString(StandardCharsets.UTF_8.name()).trim()
        return if (ClipboardClassifier.isValidPgnBody(text)) text else null
    }

    private fun recordLichess429(conn: HttpURLConnection) {
        val retryAfterSec = conn.getHeaderField("Retry-After")?.trim()?.toLongOrNull() ?: 60L
        val waitMs = retryAfterSec.coerceIn(60L, 3600L) * 1000L
        lichessCooldownUntilMs.set(System.currentTimeMillis() + waitMs)
    }

    private fun fetchPublicLichessGameAsync(gameId: String) {
        if (System.currentTimeMillis() < lichessCooldownUntilMs.get()) {
            feedClipTextUnbounded("CLIP_ERR|RATE_LIMIT")
            return
        }
        maia2Executor.execute {
            try {
                val url = java.net.URL("https://lichess.org/game/export/$gameId?clocks=true&evals=false&opening=true")
                val conn = (url.openConnection() as java.net.HttpURLConnection).apply {
                    connectTimeout = 12_000
                    readTimeout = 15_000
                    setRequestProperty("User-Agent", "JChess/0.1.0 (+https://github.com/JingYongLee/jchess)")
                    setRequestProperty("Accept", "application/x-chess-pgn")
                }
                val code = conn.responseCode
                if (code == 429) {
                    recordLichess429(conn)
                    feedClipTextUnbounded("CLIP_ERR|RATE_LIMIT")
                    return@execute
                }
                if (code == 200) {
                    val pgn = readBoundedPgn(conn)
                    if (pgn != null) {
                        feedClipTextUnbounded("CLIP_IN|$pgn")
                        return@execute
                    }
                }
                feedClipTextUnbounded("CLIP_ERR|FETCH")
            } catch (_: Exception) {
                feedClipTextUnbounded("CLIP_ERR|FETCH")
            }
        }
    }

    private fun fetchTablebaseAsync(fen: String) {
        maia2Executor.execute {
            try {
                val enc = java.net.URLEncoder.encode(fen, "UTF-8")
                val url = java.net.URL("https://tablebase.lichess.org/standard?fen=$enc&dtc=never")
                val conn = (url.openConnection() as java.net.HttpURLConnection).apply {
                    connectTimeout = 10_000
                    readTimeout = 12_000
                    setRequestProperty("Accept", "application/json")
                }
                if (conn.responseCode != 200) {
                    feedClipText("FEN_TAG|$fen\nTB_ERR".toByteArray(StandardCharsets.UTF_8))
                    return@execute
                }
                val body = conn.inputStream.bufferedReader(StandardCharsets.UTF_8).use { it.readText() }
                val root = org.json.JSONObject(body)
                val cat = root.optString("category", "unknown")
                val dtz = root.optInt("dtz", 0)
                val arr = root.optJSONArray("moves")
                val rows = ArrayList<String>()
                if (arr != null) {
                    val limit = minOf(arr.length(), 8)
                    for (i in 0 until limit) {
                        val m = arr.getJSONObject(i)
                        val san = m.optString("san", "")
                        val uci = m.optString("uci", "")
                        val mc = m.optString("category", "")
                        val md = m.optInt("dtz", 0)
                        if (san.isNotEmpty() && uci.isNotEmpty()) {
                            rows.add("$san:$uci:$mc:$md")
                        }
                    }
                }
                val payload = "FEN_TAG|$fen\nTB_OK|$cat|$dtz|${rows.joinToString(",")}"
                feedClipText(payload.toByteArray(StandardCharsets.UTF_8))
            } catch (_: Exception) {
                feedClipText("FEN_TAG|$fen\nTB_ERR".toByteArray(StandardCharsets.UTF_8))
            }
        }
    }

    private fun downloadLc0NetworkAsync() {
        val dir = File(filesDir, "lc0").apply { mkdirs() }
        val dst = File(dir, "t1-256x10-distilled-swa-2432500.pb.gz")
        if (dst.exists() && dst.length() > 100_000L) {
            feedClipText("LC0_READY|${dst.absolutePath}".toByteArray(StandardCharsets.UTF_8))
            return
        }
        Toast.makeText(this, "Downloading Lc0 network (~35 MB)...", Toast.LENGTH_SHORT).show()
        lc0DownloadCancelled.set(false)
        maia2Executor.execute {
            val tmp = File(dir, "lc0_net.tmp")
            try {
                val conn = java.net.URL(
                    "https://storage.lczero.org/files/networks-contrib/t1-256x10-distilled-swa-2432500.pb.gz"
                ).openConnection() as java.net.HttpURLConnection
                lc0DownloadConn = conn
                conn.connectTimeout = 20_000
                conn.readTimeout = 60_000
                val md = java.security.MessageDigest.getInstance("SHA-256")
                conn.inputStream.use { input ->
                    tmp.outputStream().use { output ->
                        val buf = ByteArray(16_384)
                        while (!lc0DownloadCancelled.get()) {
                            val n = input.read(buf)
                            if (n <= 0) break
                            md.update(buf, 0, n)
                            output.write(buf, 0, n)
                        }
                    }
                }
                if (lc0DownloadCancelled.get()) {
                    tmp.delete()
                    return@execute
                }
                val digest = md.digest().joinToString("") { "%02x".format(it) }
                if (digest == "bc27a6cae8ad36f2b9a80a6ad9dabb0d6fda25b1e7f481a79bc359e14f563406") {
                    if (dst.exists()) dst.delete()
                    if (tmp.renameTo(dst)) {
                        feedClipText("LC0_READY|${dst.absolutePath}".toByteArray(StandardCharsets.UTF_8))
                        runOnUiThread { Toast.makeText(this, "Lc0 network ready", Toast.LENGTH_SHORT).show() }
                    } else {
                        tmp.delete()
                        feedClipText("LC0_ERR".toByteArray(StandardCharsets.UTF_8))
                        runOnUiThread { Toast.makeText(this, "Lc0 network install failed", Toast.LENGTH_SHORT).show() }
                    }
                } else {
                    tmp.delete()
                    feedClipText("LC0_ERR".toByteArray(StandardCharsets.UTF_8))
                    runOnUiThread { Toast.makeText(this, "Lc0 network SHA-256 mismatch", Toast.LENGTH_SHORT).show() }
                }
            } catch (_: Exception) {
                tmp.delete()
                feedClipText("LC0_ERR".toByteArray(StandardCharsets.UTF_8))
                runOnUiThread { Toast.makeText(this, "Lc0 network download failed", Toast.LENGTH_SHORT).show() }
            } finally {
                lc0DownloadConn = null
                if (tmp.exists()) tmp.delete()
            }
        }
    }

    private fun runMaia2PredictAsync(eloSelf: Int, eloOppo: Int, fen: String, legals: List<String>) {
        val eng = maia2Engine ?: return
        maia2Executor.execute {
            val payloadBytes = eng.predictPayload(fen, eloSelf, eloOppo, legals) ?: return@execute
            feedClipText(payloadBytes)
        }
    }

    override fun onStart() {
        super.onStart()
        registerNetworkMonitor()
        pushNetworkStatus(force = true)
    }

    override fun onResume() {
        super.onResume()
        // Reconcile abandoned OAuth browser flows when user returns without a callback URI
        if (activePkce != null && intent?.data == null) {
            activePkce = null
            feedClipText("LICHESS_SIGNED_OUT".toByteArray(StandardCharsets.UTF_8))
        }
        pushNetworkStatus(force = false)
    }

    private fun registerNetworkMonitor() {
        if (networkCallback != null) return
        val cm = getSystemService(Context.CONNECTIVITY_SERVICE) as? android.net.ConnectivityManager ?: return
        val cb = object : android.net.ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: android.net.Network) {
                pushNetworkStatus(force = false)
            }
            override fun onCapabilitiesChanged(network: android.net.Network, caps: android.net.NetworkCapabilities) {
                pushNetworkStatus(force = false)
            }
            override fun onLost(network: android.net.Network) {
                pushNetworkStatus(force = false)
            }
        }
        try {
            cm.registerDefaultNetworkCallback(cb)
            networkCallback = cb
        } catch (_: Exception) {
            // Fall back to onResume snapshot if permission/API unavailable
        }
    }

    private fun unregisterNetworkMonitor() {
        val cb = networkCallback ?: return
        networkCallback = null
        val cm = getSystemService(Context.CONNECTIVITY_SERVICE) as? android.net.ConnectivityManager ?: return
        try {
            cm.unregisterNetworkCallback(cb)
        } catch (_: Exception) {}
    }

    private fun pushNetworkStatus(force: Boolean = false) {
        val cm = getSystemService(Context.CONNECTIVITY_SERVICE) as? android.net.ConnectivityManager
        val net = cm?.activeNetwork
        val caps = if (net != null) cm.getNetworkCapabilities(net) else null
        val validated = caps != null &&
            caps.hasCapability(android.net.NetworkCapabilities.NET_CAPABILITY_INTERNET) &&
            caps.hasCapability(android.net.NetworkCapabilities.NET_CAPABILITY_VALIDATED)
        val status = when {
            !validated -> "offline"
            !caps.hasCapability(android.net.NetworkCapabilities.NET_CAPABILITY_NOT_METERED) -> "metered"
            else -> "online"
        }
        if (force || status != lastPushedNetStatus) {
            lastPushedNetStatus = status
            feedClipText("NET_STATUS|$status".toByteArray(StandardCharsets.UTF_8))
        }
    }

    override fun onPause() {
        cancelSecondaryPointerGesture(bloodView)
        super.onPause()
    }

    override fun onStop() {
        cancelSecondaryPointerGesture(bloodView)
        super.onStop()
        unregisterNetworkMonitor()
        applyPendingLauncherIconIfNeeded()
    }

    private fun applyPendingLauncherIconIfNeeded() {
        val targetKey = pendingIconKey ?: return
        val prefs = getSharedPreferences("jchess_brand", Context.MODE_PRIVATE)
        val currentKey = prefs.getString("active_launcher_icon", "green") ?: "green"
        if (targetKey == currentKey) return
        val targetClass = launcherAliases[targetKey] ?: return
        val pm = packageManager
        // Enable the new launcher alias BEFORE disabling old ones so the icon never vanishes.
        pm.setComponentEnabledSetting(
            ComponentName(this, targetClass),
            PackageManager.COMPONENT_ENABLED_STATE_ENABLED,
            PackageManager.DONT_KILL_APP,
        )
        for ((key, cls) in launcherAliases) {
            if (key != targetKey) {
                pm.setComponentEnabledSetting(
                    ComponentName(this, cls),
                    PackageManager.COMPONENT_ENABLED_STATE_DISABLED,
                    PackageManager.DONT_KILL_APP,
                )
            }
        }
        prefs.edit().putString("active_launcher_icon", targetKey).apply()
    }

    private fun deliverPendingHostConfig(view: BloodView) {
        val payload = pendingHostConfigPayload ?: return
        val ok = view.postEvent(FoldWindowBridge.EVENT_CODE_HOST_CONFIG, payload)
        if (ok) {
            view.requestFrame()
        } else {
            Log.w("JChess", "BloodView.postEvent(HOST_CONFIG) returned false (attached=${view.isAttachedToWindow})")
        }
    }

    private fun verifyExtractedPieceAssets(regentDir: File) {
        val expected = listOf(
            "wK.svg", "wQ.svg", "wR.svg", "wB.svg", "wN.svg", "wP.svg",
            "bK.svg", "bQ.svg", "bR.svg", "bB.svg", "bN.svg", "bP.svg",
        )
        val missing = expected.filter { name ->
            val f = File(regentDir, name)
            !f.isFile || f.length() <= 0L
        }
        if (missing.isNotEmpty()) {
            Log.w("JChess", "Missing extracted piece SVGs in ${regentDir.absolutePath}: $missing")
        }
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        val localeTag = newConfig.locales.get(0)?.toLanguageTag() ?: "en"
        feedClipText("LOCALE|$localeTag".toByteArray(StandardCharsets.UTF_8))
        bloodView?.let { v ->
            cancelSecondaryPointerGesture(v)
            val savedIcon = getSharedPreferences("jchess_brand", Context.MODE_PRIVATE)
                .getString("active_launcher_icon", "green")
            val isLightBars = savedIcon == "porcelain"
            WindowCompat.getInsetsController(window, v).apply {
                isAppearanceLightStatusBars = isLightBars
                isAppearanceLightNavigationBars = isLightBars
            }
            foldWindowBridge?.pushCurrent(force = true)
            v.requestFrame()
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        val isDebuggable = BuildConfig.DEBUG &&
            (applicationInfo.flags and android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE) != 0
        if (isDebuggable) {
            val vrtStateExtra = intent.getStringExtra("vrt_state")?.trim().orEmpty()
            val vrtLaunchId = intent.getStringExtra("vrt_launch_id")?.trim().orEmpty().ifEmpty { "intent" }
            if (vrtStateExtra.isNotEmpty()) {
                val cfgStr = "v1|${filesDir.absolutePath}|1|$vrtStateExtra|$vrtLaunchId"
                pendingHostConfigPayload = cfgStr.toByteArray(StandardCharsets.UTF_8)
                bloodView?.let { v ->
                    deliverPendingHostConfig(v)
                    foldWindowBridge?.pushCurrent(force = false)
                }
            }
        }
        val pkce = activePkce ?: return
        val code = LichessOAuthHelper.parseCallbackCode(intent.data, pkce.state) ?: return
        activePkce = null
        Toast.makeText(this, "Completing Lichess sign-in...", Toast.LENGTH_SHORT).show()
        Thread({
            val res = LichessOAuthHelper.exchangeCodeForToken(code, pkce.verifier)
            if (res.isSuccess) {
                val token = res.getOrThrow()
                val username = LichessOAuthHelper.fetchUsername(token)
                lichessToken = token
                getSharedPreferences("jchess_lichess", Context.MODE_PRIVATE)
                    .edit()
                    .putString("access_token", token)
                    .putString("username", username)
                    .apply()
                feedClipText("LICHESS_AUTH|$username".toByteArray(StandardCharsets.UTF_8))
                runOnUiThread {
                    Toast.makeText(this, "Connected as $username", Toast.LENGTH_SHORT).show()
                }
            } else {
                feedClipText("LICHESS_SIGNED_OUT".toByteArray(StandardCharsets.UTF_8))
                runOnUiThread {
                    Toast.makeText(this, "Lichess sign-in failed", Toast.LENGTH_SHORT).show()
                }
            }
        }, "jchess-oauth-token").apply {
            isDaemon = true
            start()
        }
    }

    private fun fetchLichessStudyPgnAsync(studyId: String, chapterId: String) {
        if (System.currentTimeMillis() < lichessCooldownUntilMs.get()) {
            feedClipTextUnbounded("CLIP_ERR|RATE_LIMIT")
            return
        }
        maia2Executor.execute {
            try {
                val path = if (chapterId.isNotEmpty()) "$studyId/$chapterId.pgn" else "$studyId.pgn"
                val url = URL("https://lichess.org/api/study/$path?clocks=true&comments=true")
                val conn = (url.openConnection() as HttpURLConnection).apply {
                    connectTimeout = 12_000
                    readTimeout = 15_000
                    setRequestProperty("User-Agent", "JChess/0.1.0 (+https://github.com/JingYongLee/jchess)")
                    setRequestProperty("Accept", "application/x-chess-pgn")
                    lichessToken?.let { setRequestProperty("Authorization", "Bearer $it") }
                }
                val code = conn.responseCode
                if (code == 429) {
                    recordLichess429(conn)
                    feedClipTextUnbounded("CLIP_ERR|RATE_LIMIT")
                    return@execute
                }
                if (code == 200) {
                    val pgn = readBoundedPgn(conn)
                    if (pgn != null) {
                        feedClipTextUnbounded("CLIP_IN|$pgn")
                        return@execute
                    }
                }
                feedClipTextUnbounded("CLIP_ERR|FETCH")
            } catch (_: Exception) {
                feedClipTextUnbounded("CLIP_ERR|FETCH")
            }
        }
    }

    private fun fetchPlayerExplorerAsync(username: String, color: String, fen: String, gen: Long = 0L) {
        val tagPrefix = "FEN_TAG|$fen\nGEN|$gen|"
        if (username.isEmpty() || username.equals("Connected", ignoreCase = true)) {
            val tok = lichessToken
            if (!tok.isNullOrEmpty()) {
                maia2Executor.execute {
                    val realUser = LichessOAuthHelper.fetchUsername(tok).trim()
                    if (realUser.isNotEmpty() && !realUser.equals("Connected", ignoreCase = true)) {
                        getSharedPreferences("jchess_lichess", Context.MODE_PRIVATE)
                            .edit().putString("username", realUser).apply()
                        feedClipText("LICHESS_AUTH|$realUser".toByteArray(StandardCharsets.UTF_8))
                        fetchPlayerExplorerAsync(realUser, color, fen, gen)
                    } else {
                        feedClipText("${tagPrefix}USER_GAMES_OK\n".toByteArray(StandardCharsets.UTF_8))
                    }
                }
            } else {
                feedClipText("${tagPrefix}USER_GAMES_OK\n".toByteArray(StandardCharsets.UTF_8))
            }
            return
        }
        val safeColor = if (color == "black") "black" else "white"
        val cacheKey = "player|${username.lowercase()}|$safeColor|$fen"
        val cached = synchronized(mastersCache) { mastersCache[cacheKey] }
        if (cached != null) {
            feedClipText("$tagPrefix$cached".toByteArray(StandardCharsets.UTF_8))
            return
        }
        maia2Executor.execute {
            try {
                val encUser = URLEncoder.encode(username, "UTF-8")
                val encFen = URLEncoder.encode(fen, "UTF-8")
                val url = URL("https://explorer.lichess.org/player?player=$encUser&color=$safeColor&fen=$encFen&recentGames=4")
                val conn = (url.openConnection() as HttpURLConnection).apply {
                    requestMethod = "GET"
                    connectTimeout = 10_000
                    readTimeout = 15_000
                    setRequestProperty("Accept", "application/x-ndjson")
                    setRequestProperty("User-Agent", "jchess-android/0.1.0")
                    lichessToken?.let { setRequestProperty("Authorization", "Bearer $it") }
                }
                val code = conn.responseCode
                if (code == 429) {
                    feedClipText("${tagPrefix}MASTERS_429".toByteArray(StandardCharsets.UTF_8))
                } else if (code == 401) {
                    feedClipText("${tagPrefix}MASTERS_401".toByteArray(StandardCharsets.UTF_8))
                } else if (code == 403) {
                    feedClipText("${tagPrefix}MASTERS_403".toByteArray(StandardCharsets.UTF_8))
                } else if (code in 200..299) {
                    // Player Explorer streams NDJSON; the last non-empty JSON line is the final aggregated response.
                    var lastLine = ""
                    conn.inputStream.bufferedReader(StandardCharsets.UTF_8).useLines { lines ->
                        for (line in lines) {
                            val t = line.trim()
                            if (t.startsWith("{")) {
                                lastLine = t
                            }
                        }
                    }
                    val sb = StringBuilder("USER_GAMES_OK\n")
                    if (lastLine.isNotEmpty()) {
                        val json = JSONObject(lastLine)
                        val moves = json.optJSONArray("moves")
                        if (moves != null) {
                            for (i in 0 until minOf(moves.length(), 5)) {
                                val m = moves.getJSONObject(i)
                                val w = m.optLong("white", 0L)
                                val d = m.optLong("draws", 0L)
                                val b = m.optLong("black", 0L)
                                val tot = maxOf(1L, w + d + b)
                                val wp = (w * 100L) / tot
                                val dp = (d * 100L) / tot
                                val bp = maxOf(0L, 100L - wp - dp)
                                sb.append(m.optString("san")).append('|')
                                    .append(m.optString("uci")).append('|')
                                    .append("$tot").append('|')
                                    .append("$wp/$dp/$bp%").append('|')
                                    .append(wp).append('|')
                                    .append(dp).append('|')
                                    .append(bp).append('\n')
                            }
                        }
                        val recentGames = json.optJSONArray("recentGames")
                        if (recentGames != null) {
                            for (i in 0 until minOf(recentGames.length(), 4)) {
                                val g = recentGames.getJSONObject(i)
                                val gid = g.optString("id")
                                val wName = g.optJSONObject("white")?.optString("name") ?: "White"
                                val bName = g.optJSONObject("black")?.optString("name") ?: "Black"
                                val yr = if (g.has("year") && !g.isNull("year")) g.optInt("year").toString() else ""
                                val res = when (g.optString("winner")) {
                                    "white" -> "1-0"
                                    "black" -> "0-1"
                                    else -> "1/2"
                                }
                                if (gid.isNotEmpty()) {
                                    sb.append("G|").append(gid).append('|')
                                        .append(wName).append('|')
                                        .append(bName).append('|')
                                        .append(yr).append('|')
                                        .append(res).append('\n')
                                }
                            }
                        }
                    }
                    val payload = sb.toString()
                    synchronized(mastersCache) { mastersCache[cacheKey] = payload }
                    feedClipText("$tagPrefix$payload".toByteArray(StandardCharsets.UTF_8))
                } else {
                    feedClipText("${tagPrefix}MASTERS_ERR".toByteArray(StandardCharsets.UTF_8))
                }
                conn.disconnect()
            } catch (_: java.net.UnknownHostException) {
                feedClipText("${tagPrefix}MASTERS_OFFLINE".toByteArray(StandardCharsets.UTF_8))
            } catch (_: Exception) {
                feedClipText("${tagPrefix}MASTERS_ERR".toByteArray(StandardCharsets.UTF_8))
            }
        }
    }

    private fun fetchCloudEvalAsync(fen: String) {
        maia2Executor.execute {
            try {
                val enc = URLEncoder.encode(fen, "UTF-8")
                val conn = (URL("https://lichess.org/api/cloud-eval?fen=$enc&multiPv=1").openConnection() as HttpURLConnection).apply {
                    requestMethod = "GET"
                    connectTimeout = 6_000
                    readTimeout = 8_000
                    setRequestProperty("Accept", "application/json")
                    setRequestProperty("User-Agent", "jchess-android/0.1.0")
                }
                if (conn.responseCode == 200) {
                    val body = conn.inputStream.bufferedReader(StandardCharsets.UTF_8).use { it.readText() }
                    val json = JSONObject(body)
                    val depth = json.optInt("depth", 30)
                    val pvs = json.optJSONArray("pvs")
                    if (pvs != null && pvs.length() > 0) {
                        val pv0 = pvs.getJSONObject(0)
                        val cp = if (pv0.has("cp")) pv0.optInt("cp", 0) else if (pv0.optInt("mate", 0) > 0) 9999 else -9999
                        val moves = pv0.optString("moves", "")
                        if (moves.isNotEmpty()) {
                            val payload = "FEN_TAG|$fen\nCLOUD_EVAL_OK|$depth|$cp|$moves"
                            feedClipText(payload.toByteArray(StandardCharsets.UTF_8))
                        }
                    }
                }
                conn.disconnect()
            } catch (_: Exception) {
                // Gracefully fall back to active local engine
            }
        }
    }

    private fun fetchExplorerAsync(endpoint: String, fen: String, gen: Long = 0L) {
        val tagPrefix = "FEN_TAG|$fen\nGEN|$gen|"
        val cacheKey = "$endpoint|$fen"
        val cached = synchronized(mastersCache) { mastersCache[cacheKey] }
        if (cached != null) {
            feedClipText("$tagPrefix$cached".toByteArray(StandardCharsets.UTF_8))
            return
        }
        Thread({
            try {
                val encoded = URLEncoder.encode(fen, "UTF-8")
                val conn = (URL("https://explorer.lichess.org/$endpoint?fen=$encoded&moves=5").openConnection() as HttpURLConnection).apply {
                    requestMethod = "GET"
                    connectTimeout = 8_000
                    readTimeout = 8_000
                    setRequestProperty("Accept", "application/json")
                    setRequestProperty("User-Agent", "jchess-android/0.1.0")
                    lichessToken?.let { setRequestProperty("Authorization", "Bearer $it") }
                }
                val code = conn.responseCode
                if (code == 429) {
                    feedClipText("${tagPrefix}MASTERS_429".toByteArray(StandardCharsets.UTF_8))
                } else if (code == 401) {
                    feedClipText("${tagPrefix}MASTERS_401".toByteArray(StandardCharsets.UTF_8))
                } else if (code == 403) {
                    feedClipText("${tagPrefix}MASTERS_403".toByteArray(StandardCharsets.UTF_8))
                } else if (code in 200..299) {
                    val body = conn.inputStream.bufferedReader(StandardCharsets.UTF_8).readText()
                    val json = JSONObject(body)
                    val moves = json.optJSONArray("moves")
                    val sb = StringBuilder("MASTERS_OK\n")
                    if (moves != null) {
                        for (i in 0 until minOf(moves.length(), 5)) {
                            val m = moves.getJSONObject(i)
                            val w = m.optLong("white", 0L)
                            val d = m.optLong("draws", 0L)
                            val b = m.optLong("black", 0L)
                            val tot = maxOf(1L, w + d + b)
                            val wp = (w * 100L) / tot
                            val dp = (d * 100L) / tot
                            val bp = maxOf(0L, 100L - wp - dp)
                            sb.append(m.optString("san")).append('|')
                                .append(m.optString("uci")).append('|')
                                .append("$tot").append('|')
                                .append("$wp/$dp/$bp%").append('|')
                                .append(wp).append('|')
                                .append(dp).append('|')
                                .append(bp).append('\n')
                        }
                    }
                    val topGames = json.optJSONArray("topGames")
                    if (topGames != null) {
                        for (i in 0 until minOf(topGames.length(), 4)) {
                            val g = topGames.getJSONObject(i)
                            val gid = g.optString("id")
                            val wName = g.optJSONObject("white")?.optString("name")?.substringBefore(",") ?: "White"
                            val bName = g.optJSONObject("black")?.optString("name")?.substringBefore(",") ?: "Black"
                            val yr = if (g.has("year") && !g.isNull("year")) g.optInt("year").toString() else ""
                            val res = when (g.optString("winner")) {
                                "white" -> "1-0"
                                "black" -> "0-1"
                                else -> "1/2"
                            }
                            if (gid.isNotEmpty()) {
                                sb.append("G|").append(gid).append('|')
                                    .append(wName).append('|')
                                    .append(bName).append('|')
                                    .append(yr).append('|')
                                    .append(res).append('\n')
                            }
                        }
                    }
                    val payload = sb.toString()
                    synchronized(mastersCache) { mastersCache[cacheKey] = payload }
                    feedClipText("$tagPrefix$payload".toByteArray(StandardCharsets.UTF_8))
                } else {
                    feedClipText("${tagPrefix}MASTERS_ERR".toByteArray(StandardCharsets.UTF_8))
                }
                conn.disconnect()
            } catch (_: java.net.UnknownHostException) {
                feedClipText("${tagPrefix}MASTERS_OFFLINE".toByteArray(StandardCharsets.UTF_8))
            } catch (_: Exception) {
                feedClipText("${tagPrefix}MASTERS_ERR".toByteArray(StandardCharsets.UTF_8))
            }
        }, "jchess-masters-http").apply {
            isDaemon = true
            start()
        }
    }

    override fun onDestroy() {
        try { unregisterReceiver(btStateReceiver) } catch (_: Exception) {}
        bleTransport?.stop()
        bleTransport = null
        chessComClient?.shutdown()
        chessComClient = null
        hostEffectDispatcher?.stop()
        hostEffectDispatcher = null
        engineHost?.stop()
        engineHost = null
        maia2Engine?.close()
        maia2Engine = null
        SoundPlayer.release()
        maia2Executor.shutdownNow()
        super.onDestroy()
    }

    private fun extractAssetTree(assetDir: String, targetDir: File) {
        val entries = try {
            assets.list(assetDir) ?: return
        } catch (_: Exception) {
            return
        }
        if (entries.isEmpty()) return
        targetDir.mkdirs()
        for (entry in entries) {
            val childAsset = "$assetDir/$entry"
            val childFile = File(targetDir, entry)
            val sub = try {
                assets.list(childAsset)
            } catch (_: Exception) {
                null
            }
            if (sub != null && sub.isNotEmpty()) {
                extractAssetTree(childAsset, childFile)
            } else {
                extractAssetIfMissing(childAsset, childFile)
            }
        }
    }

    private fun extractAssetIfMissing(assetPath: String, target: File): File? {
        return try {
            val expectedBytes = assets.open(assetPath).use { it.readBytes() }
            if (target.exists() && target.length() == expectedBytes.size.toLong()) {
                return target
            }
            target.parentFile?.mkdirs()
            target.writeBytes(expectedBytes)
            target
        } catch (_: Exception) {
            if (target.exists() && target.length() > 0L) target else null
        }
    }

    private val secondaryPointerTracker = SecondaryPointerTracker()
    private val bloodViewWinLoc = IntArray(2)
    private val focusedEditorWinLoc = IntArray(2)

    private fun isEditorInputFocused(v: BloodView): Boolean {
        return v.isComposingText() || currentFocus is EditText || v.findFocus() is EditText
    }

    private fun isPointerOverFocusedEditText(v: BloodView, ev: MotionEvent): Boolean {
        val focused = (currentFocus as? EditText) ?: (v.findFocus() as? EditText) ?: return false
        if (!focused.isAttachedToWindow || focused.visibility != View.VISIBLE) return false
        focused.getLocationOnScreen(focusedEditorWinLoc)
        val x = ev.rawX
        val y = ev.rawY
        val left = focusedEditorWinLoc[0].toFloat()
        val top = focusedEditorWinLoc[1].toFloat()
        return x >= left && x < left + focused.width && y >= top && y < top + focused.height
    }

    private fun postSecondaryPointerCancel(v: BloodView?) {
        v?.postEvent(
            HardwareInputBridge.EVENT_CODE_POINTER_SEC,
            HardwareInputBridge.encodePointerSecPayload(HardwareInputBridge.PTR_PHASE_CANCEL, 0, 0, 0),
        )
    }

    private fun cancelSecondaryPointerGesture(v: BloodView?) {
        if (!secondaryPointerTracker.cancelIfActive()) return
        postSecondaryPointerCancel(v)
    }

    private fun postSecondaryPointer(v: BloodView, phase: Int, ev: MotionEvent, pointerIndex: Int): Boolean {
        if (pointerIndex !in 0 until ev.pointerCount) return false
        v.getLocationOnScreen(bloodViewWinLoc)
        val density = resources.displayMetrics.density.coerceAtLeast(1f)
        val localX = if (pointerIndex == 0) {
            ev.rawX - bloodViewWinLoc[0].toFloat()
        } else {
            ev.rawX + (ev.getX(pointerIndex) - ev.getX(0)) - bloodViewWinLoc[0].toFloat()
        }
        val localY = if (pointerIndex == 0) {
            ev.rawY - bloodViewWinLoc[1].toFloat()
        } else {
            ev.rawY + (ev.getY(pointerIndex) - ev.getY(0)) - bloodViewWinLoc[1].toFloat()
        }
        val xDp16 = Math.round(localX / density * 16f)
        val yDp16 = Math.round(localY / density * 16f)
        val mods = HardwareInputBridge.pointerModsFromMeta(ev.metaState)
        return v.postEvent(
            HardwareInputBridge.EVENT_CODE_POINTER_SEC,
            HardwareInputBridge.encodePointerSecPayload(phase, mods, xDp16, yDp16),
        )
    }

    private fun handleHardwareKeyDown(event: KeyEvent): Boolean {
        val v = bloodView
        if (v != null && !isEditorInputFocused(v)) {
            val mapped = HardwareInputBridge.mapKeyShortcut(event.keyCode, event.metaState, event.repeatCount)
            if (mapped != null) {
                v.postEvent(
                    HardwareInputBridge.EVENT_CODE_HW_KEY,
                    HardwareInputBridge.encodeHwKeyPayload(mapped.first, mapped.second),
                )
                return true
            }
        }
        return false
    }

    // androidx.core.app.ComponentActivity is @RestrictTo(LIBRARY_GROUP_PREFIX), which triggers
    // Lint RestrictedApi when overriding Activity.dispatchKeyEvent on androidx.activity.ComponentActivity.
    @SuppressLint("RestrictedApi")
    override fun dispatchKeyEvent(event: KeyEvent): Boolean {
        val v = bloodView
        if (v != null && HardwareInputBridge.shouldSuppressRepeatKey(
                action = event.action,
                keyCode = event.keyCode,
                repeatCount = event.repeatCount,
                editorFocused = isEditorInputFocused(v),
            )
        ) {
            return true
        }
        return super.dispatchKeyEvent(event)
    }

    override fun onKeyDown(keyCode: Int, event: KeyEvent): Boolean {
        if (handleHardwareKeyDown(event)) return true
        return super.onKeyDown(keyCode, event)
    }

    override fun onKeyShortcut(keyCode: Int, event: KeyEvent): Boolean {
        if (handleHardwareKeyDown(event)) return true
        return super.onKeyShortcut(keyCode, event)
    }

    override fun dispatchTouchEvent(ev: MotionEvent): Boolean {
        val v = bloodView
        if (v != null) {
            val decision = secondaryPointerTracker.onTouchEvent(
                actionMasked = ev.actionMasked,
                actionIndex = ev.actionIndex,
                deviceId = ev.deviceId,
                source = ev.source,
                buttonState = ev.buttonState,
                pointerCount = ev.pointerCount,
                pointerIdAt = { idx -> ev.getPointerId(idx) },
                toolTypeAt = { idx -> ev.getToolType(idx) },
                findPointerIndex = { pid -> ev.findPointerIndex(pid) },
                editorFocused = isEditorInputFocused(v),
                pointerOverFocusedEditor = isPointerOverFocusedEditText(v, ev),
            )
            when (decision.action) {
                SecondaryPointerAction.SEND_DOWN -> {
                    val pid = if (decision.pointerIndex in 0 until ev.pointerCount) {
                        ev.getPointerId(decision.pointerIndex)
                    } else {
                        MotionEvent.INVALID_POINTER_ID
                    }
                    if (pid != MotionEvent.INVALID_POINTER_ID &&
                        postSecondaryPointer(v, HardwareInputBridge.PTR_PHASE_DOWN, ev, decision.pointerIndex)
                    ) {
                        secondaryPointerTracker.commitStarted(ev.deviceId, ev.source, pid)
                    }
                }
                SecondaryPointerAction.SEND_MOVE -> {
                    postSecondaryPointer(v, HardwareInputBridge.PTR_PHASE_MOVE, ev, decision.pointerIndex)
                }
                SecondaryPointerAction.SEND_UP -> {
                    postSecondaryPointer(v, HardwareInputBridge.PTR_PHASE_UP, ev, decision.pointerIndex)
                }
                SecondaryPointerAction.SEND_CANCEL -> {
                    postSecondaryPointerCancel(v)
                }
                SecondaryPointerAction.CONSUME_NO_OP, SecondaryPointerAction.NONE -> Unit
            }
            if (decision.consume) return true
        }
        return super.dispatchTouchEvent(ev)
    }

    override fun dispatchGenericMotionEvent(ev: MotionEvent): Boolean {
        val v = bloodView
        if (v != null) {
            val decision = secondaryPointerTracker.onGenericMotionEvent(
                actionMasked = ev.actionMasked,
                actionIndex = ev.actionIndex,
                actionButton = ev.actionButton,
                deviceId = ev.deviceId,
                source = ev.source,
                pointerCount = ev.pointerCount,
                pointerIdAt = { idx -> ev.getPointerId(idx) },
                toolTypeAt = { idx -> ev.getToolType(idx) },
                findPointerIndex = { pid -> ev.findPointerIndex(pid) },
                editorFocused = isEditorInputFocused(v),
                pointerOverFocusedEditor = isPointerOverFocusedEditText(v, ev),
            )
            when (decision.action) {
                SecondaryPointerAction.SEND_DOWN -> {
                    val pid = if (decision.pointerIndex in 0 until ev.pointerCount) {
                        ev.getPointerId(decision.pointerIndex)
                    } else {
                        MotionEvent.INVALID_POINTER_ID
                    }
                    if (pid != MotionEvent.INVALID_POINTER_ID &&
                        postSecondaryPointer(v, HardwareInputBridge.PTR_PHASE_DOWN, ev, decision.pointerIndex)
                    ) {
                        secondaryPointerTracker.commitStarted(ev.deviceId, ev.source, pid)
                    }
                }
                SecondaryPointerAction.SEND_UP -> {
                    postSecondaryPointer(v, HardwareInputBridge.PTR_PHASE_UP, ev, decision.pointerIndex)
                }
                SecondaryPointerAction.SEND_CANCEL -> {
                    postSecondaryPointerCancel(v)
                }
                SecondaryPointerAction.SEND_MOVE, SecondaryPointerAction.CONSUME_NO_OP, SecondaryPointerAction.NONE -> Unit
            }
            if (decision.consume) return true
        }
        return super.dispatchGenericMotionEvent(ev)
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (!hasFocus) {
            cancelSecondaryPointerGesture(bloodView)
        }
    }

    override fun onProvideKeyboardShortcuts(
        data: MutableList<KeyboardShortcutGroup>,
        menu: Menu?,
        deviceId: Int,
    ) {
        super.onProvideKeyboardShortcuts(data, menu, deviceId)
        data.addAll(HardwareInputBridge.buildShortcutGroups(this))
    }
}

internal enum class SecondaryPointerAction {
    NONE,
    CONSUME_NO_OP,
    SEND_DOWN,
    SEND_MOVE,
    SEND_UP,
    SEND_CANCEL,
}

internal data class SecondaryPointerDecision(
    val action: SecondaryPointerAction,
    val pointerIndex: Int = -1,
    val consume: Boolean = false,
)

/**
 * Tracks secondary-button pointer gesture ownership strictly by `(deviceId, source, pointerId)`.
 *
 * Handles `ACTION_CANCEL` for the owning stream before pointer lookup and cancels cleanly
 * (never substituting pointer index `0`) whenever the owning pointer ID disappears.
 */
internal class SecondaryPointerTracker {
    var active: Boolean = false
        private set
    var ownerDeviceId: Int = -1
        private set
    var ownerSource: Int = 0
        private set
    var ownerPointerId: Int = MotionEvent.INVALID_POINTER_ID
        private set

    fun commitStarted(deviceId: Int, source: Int, pointerId: Int) {
        if (pointerId == MotionEvent.INVALID_POINTER_ID) return
        active = true
        ownerDeviceId = deviceId
        ownerSource = source
        ownerPointerId = pointerId
    }

    fun cancelIfActive(): Boolean {
        if (!active) return false
        reset()
        return true
    }

    private fun reset() {
        active = false
        ownerDeviceId = -1
        ownerSource = 0
        ownerPointerId = MotionEvent.INVALID_POINTER_ID
    }

    private fun matchesOwnerStream(deviceId: Int, source: Int): Boolean {
        return deviceId == ownerDeviceId && source == ownerSource
    }

    fun onTouchEvent(
        actionMasked: Int,
        actionIndex: Int,
        deviceId: Int,
        source: Int,
        buttonState: Int,
        pointerCount: Int,
        pointerIdAt: (Int) -> Int,
        toolTypeAt: (Int) -> Int,
        findPointerIndex: (Int) -> Int,
        editorFocused: Boolean,
        pointerOverFocusedEditor: Boolean,
    ): SecondaryPointerDecision {
        val isSecDown = actionMasked == MotionEvent.ACTION_DOWN &&
            (buttonState and MotionEvent.BUTTON_SECONDARY) != 0
        if (isSecDown) {
            val toolType = if (actionIndex in 0 until pointerCount) toolTypeAt(actionIndex) else MotionEvent.TOOL_TYPE_UNKNOWN
            if (HardwareInputBridge.shouldInterceptSecondaryPointer(
                    source = source,
                    toolType = toolType,
                    editorFocused = editorFocused,
                    pointerOverFocusedEditor = pointerOverFocusedEditor,
                )
            ) {
                if (!active) {
                    val pid = if (actionIndex in 0 until pointerCount) pointerIdAt(actionIndex) else MotionEvent.INVALID_POINTER_ID
                    if (pid == MotionEvent.INVALID_POINTER_ID) {
                        return SecondaryPointerDecision(SecondaryPointerAction.CONSUME_NO_OP, consume = true)
                    }
                    return SecondaryPointerDecision(SecondaryPointerAction.SEND_DOWN, pointerIndex = actionIndex, consume = true)
                }
                return SecondaryPointerDecision(SecondaryPointerAction.CONSUME_NO_OP, consume = true)
            }
            return SecondaryPointerDecision(SecondaryPointerAction.NONE, consume = false)
        }

        if (!active || !matchesOwnerStream(deviceId, source)) {
            return SecondaryPointerDecision(SecondaryPointerAction.NONE, consume = false)
        }

        // Handle cancellation for the owning input stream BEFORE pointer ID lookup
        // so a cancel carrying a missing/changed pointer ID never strands the gesture.
        if (actionMasked == MotionEvent.ACTION_CANCEL) {
            reset()
            return SecondaryPointerDecision(SecondaryPointerAction.SEND_CANCEL, consume = true)
        }

        val secIndex = if (ownerPointerId != MotionEvent.INVALID_POINTER_ID) {
            findPointerIndex(ownerPointerId)
        } else {
            -1
        }
        if (secIndex < 0 || secIndex >= pointerCount) {
            if (actionMasked == MotionEvent.ACTION_UP ||
                actionMasked == MotionEvent.ACTION_POINTER_UP ||
                actionMasked == MotionEvent.ACTION_MOVE ||
                actionMasked == MotionEvent.ACTION_DOWN
            ) {
                reset()
                return SecondaryPointerDecision(SecondaryPointerAction.SEND_CANCEL, consume = true)
            }
            return SecondaryPointerDecision(SecondaryPointerAction.NONE, consume = false)
        }

        if (!HardwareInputBridge.isSecondaryPointerToolOrSource(source, toolTypeAt(secIndex))) {
            if (actionMasked == MotionEvent.ACTION_UP || actionMasked == MotionEvent.ACTION_POINTER_UP) {
                reset()
                return SecondaryPointerDecision(SecondaryPointerAction.SEND_CANCEL, consume = true)
            }
            return SecondaryPointerDecision(SecondaryPointerAction.NONE, consume = false)
        }

        return when (actionMasked) {
            MotionEvent.ACTION_MOVE -> {
                SecondaryPointerDecision(SecondaryPointerAction.SEND_MOVE, pointerIndex = secIndex, consume = true)
            }
            MotionEvent.ACTION_UP -> {
                reset()
                SecondaryPointerDecision(SecondaryPointerAction.SEND_UP, pointerIndex = secIndex, consume = true)
            }
            MotionEvent.ACTION_POINTER_UP -> {
                if (actionIndex in 0 until pointerCount && pointerIdAt(actionIndex) == ownerPointerId) {
                    reset()
                    SecondaryPointerDecision(SecondaryPointerAction.SEND_UP, pointerIndex = secIndex, consume = true)
                } else {
                    SecondaryPointerDecision(SecondaryPointerAction.NONE, consume = false)
                }
            }
            else -> SecondaryPointerDecision(SecondaryPointerAction.NONE, consume = false)
        }
    }

    fun onGenericMotionEvent(
        actionMasked: Int,
        actionIndex: Int,
        actionButton: Int,
        deviceId: Int,
        source: Int,
        pointerCount: Int,
        pointerIdAt: (Int) -> Int,
        toolTypeAt: (Int) -> Int,
        findPointerIndex: (Int) -> Int,
        editorFocused: Boolean,
        pointerOverFocusedEditor: Boolean,
    ): SecondaryPointerDecision {
        return when (actionMasked) {
            MotionEvent.ACTION_BUTTON_PRESS -> {
                if (actionButton == MotionEvent.BUTTON_SECONDARY) {
                    val toolType = if (actionIndex in 0 until pointerCount) toolTypeAt(actionIndex) else MotionEvent.TOOL_TYPE_UNKNOWN
                    if (HardwareInputBridge.shouldInterceptSecondaryPointer(
                            source = source,
                            toolType = toolType,
                            editorFocused = editorFocused,
                            pointerOverFocusedEditor = pointerOverFocusedEditor,
                        )
                    ) {
                        if (!active) {
                            val pid = if (actionIndex in 0 until pointerCount) pointerIdAt(actionIndex) else MotionEvent.INVALID_POINTER_ID
                            if (pid == MotionEvent.INVALID_POINTER_ID) {
                                SecondaryPointerDecision(SecondaryPointerAction.CONSUME_NO_OP, consume = true)
                            } else {
                                SecondaryPointerDecision(SecondaryPointerAction.SEND_DOWN, pointerIndex = actionIndex, consume = true)
                            }
                        } else {
                            SecondaryPointerDecision(SecondaryPointerAction.CONSUME_NO_OP, consume = true)
                        }
                    } else {
                        SecondaryPointerDecision(SecondaryPointerAction.NONE, consume = false)
                    }
                } else {
                    SecondaryPointerDecision(SecondaryPointerAction.NONE, consume = false)
                }
            }
            MotionEvent.ACTION_BUTTON_RELEASE -> {
                if (actionButton == MotionEvent.BUTTON_SECONDARY && active && matchesOwnerStream(deviceId, source)) {
                    val secIndex = if (ownerPointerId != MotionEvent.INVALID_POINTER_ID) {
                        findPointerIndex(ownerPointerId)
                    } else {
                        -1
                    }
                    // Never substitute pointer index 0 when the owning pointer ID disappeared.
                    if (secIndex < 0 || secIndex >= pointerCount) {
                        reset()
                        return SecondaryPointerDecision(SecondaryPointerAction.SEND_CANCEL, consume = true)
                    }
                    if (!HardwareInputBridge.isSecondaryPointerToolOrSource(source, toolTypeAt(secIndex))) {
                        reset()
                        return SecondaryPointerDecision(SecondaryPointerAction.SEND_CANCEL, consume = true)
                    }
                    reset()
                    SecondaryPointerDecision(SecondaryPointerAction.SEND_UP, pointerIndex = secIndex, consume = true)
                } else {
                    SecondaryPointerDecision(SecondaryPointerAction.NONE, consume = false)
                }
            }
            else -> SecondaryPointerDecision(SecondaryPointerAction.NONE, consume = false)
        }
    }
}
