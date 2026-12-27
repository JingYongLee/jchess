package io.github.jingyonglee.jchess

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.system.Os
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.enableEdgeToEdge
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.nio.charset.StandardCharsets
import org.bloodlang.ui.BloodView
import org.json.JSONObject

class MainActivity : ComponentActivity() {
    private var engineHost: EngineProcessHost? = null
    private var activePkce: LichessOAuthHelper.PkceSession? = null
    @Volatile private var lichessToken: String? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()

        val dbPath = File(filesDir, "jchess.db").absolutePath
        val openingsFile = extractAssetIfMissing("openings/names.tsv", File(filesDir, "openings/names.tsv"))
        extractAssetTree("pieces", File(filesDir, "pieces"))
        val stockfishPath = File(applicationInfo.nativeLibraryDir, "libstockfish.so").absolutePath
        val patriciaPath = File(applicationInfo.nativeLibraryDir, "libpatricia.so").absolutePath
        val lc0Path = File(applicationInfo.nativeLibraryDir, "liblc0.so").absolutePath
        val engineMap = buildMap {
            if (File(stockfishPath).exists()) put("stockfish", stockfishPath)
            if (File(patriciaPath).exists()) put("patricia", patriciaPath)
            if (File(lc0Path).exists()) put("lc0", lc0Path)
        }

        Os.setenv("JCHESS_DB_PATH", dbPath, true)
        Os.setenv("JCHESS_ASSETS_DIR", filesDir.absolutePath, true)
        if (openingsFile != null) {
            Os.setenv("JCHESS_OPENINGS_PATH", openingsFile.absolutePath, true)
        }
        if (File(stockfishPath).exists()) {
            Os.setenv("JCHESS_ENGINE_PATH", stockfishPath, true)
        }

        System.loadLibrary("jchess")
        val view = BloodView(this, BloodView.Blending.SRGB)
        view.id = R.id.blood_surface
        view.setDarkStatusBarIcons(false)
        setContentView(view)

        if (engineMap.isNotEmpty()) {
            engineHost = EngineProcessHost(engineMap) { req ->
                runOnUiThread { handleClipboardRequest(req) }
            }.also { it.start() }
        }
    }

    private fun handleClipboardRequest(req: String) {
        val cm = getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager ?: return
        if (req == "PASTE") {
            val clip = cm.primaryClip
            val text = if (clip != null && clip.itemCount > 0) {
                clip.getItemAt(0).coerceToText(this)?.toString()?.trim().orEmpty()
            } else {
                ""
            }
            if (text.isNotEmpty()) {
                EngineProcessHost.nativeFeedClipText(text.toByteArray(StandardCharsets.UTF_8))
                Toast.makeText(this, "Imported from clipboard", Toast.LENGTH_SHORT).show()
            } else {
                Toast.makeText(this, "Clipboard is empty", Toast.LENGTH_SHORT).show()
            }
        } else if (req.startsWith("COPY:")) {
            val fen = req.removePrefix("COPY:")
            cm.setPrimaryClip(ClipData.newPlainText("jchess FEN", fen))
            Toast.makeText(this, "FEN copied", Toast.LENGTH_SHORT).show()
        } else if (req == "OAUTH") {
            val pkce = LichessOAuthHelper.createPkceSession()
            activePkce = pkce
            LichessOAuthHelper.launchBrowserAuth(this, pkce)
        } else if (req.startsWith("MASTERS:")) {
            val fen = req.removePrefix("MASTERS:")
            fetchMastersAsync(fen)
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        val pkce = activePkce ?: return
        val code = LichessOAuthHelper.parseCallbackCode(intent.data, pkce.state) ?: return
        Toast.makeText(this, "Lichess authorization received", Toast.LENGTH_SHORT).show()
        activePkce = null
        lichessToken = code
    }

    private fun fetchMastersAsync(fen: String) {
        Thread({
            try {
                val encoded = URLEncoder.encode(fen, "UTF-8")
                val conn = (URL("https://explorer.lichess.ovh/masters?fen=$encoded&moves=5").openConnection() as HttpURLConnection).apply {
                    requestMethod = "GET"
                    connectTimeout = 8_000
                    readTimeout = 8_000
                    setRequestProperty("Accept", "application/json")
                    setRequestProperty("User-Agent", "jchess-android/0.1.0")
                    lichessToken?.let { setRequestProperty("Authorization", "Bearer $it") }
                }
                val code = conn.responseCode
                if (code == 429) {
                    EngineProcessHost.nativeFeedClipText("MASTERS_429".toByteArray(StandardCharsets.UTF_8))
                } else if (code == 401 || code == 403) {
                    EngineProcessHost.nativeFeedClipText("MASTERS_401".toByteArray(StandardCharsets.UTF_8))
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
                                .append("${tot} games").append('|')
                                .append("$wp/$dp/$bp%\n")
                        }
                    }
                    EngineProcessHost.nativeFeedClipText(sb.toString().toByteArray(StandardCharsets.UTF_8))
                }
                conn.disconnect()
            } catch (_: Exception) {
                EngineProcessHost.nativeFeedClipText("MASTERS_401".toByteArray(StandardCharsets.UTF_8))
            }
        }, "jchess-masters-http").apply {
            isDaemon = true
            start()
        }
    }

    override fun onDestroy() {
        engineHost?.stop()
        engineHost = null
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
        if (target.exists() && target.length() > 0L) {
            return target
        }
        return try {
            target.parentFile?.mkdirs()
            assets.open(assetPath).use { input ->
                target.outputStream().use { output ->
                    input.copyTo(output)
                }
            }
            target
        } catch (_: Exception) {
            null
        }
    }
}
