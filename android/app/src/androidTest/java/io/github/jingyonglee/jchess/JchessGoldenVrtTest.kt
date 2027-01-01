package io.github.jingyonglee.jchess

import android.content.Intent
import android.graphics.BitmapFactory
import android.os.ParcelFileDescriptor
import android.util.Log
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.Configurator
import androidx.test.uiautomator.UiDevice
import org.junit.After
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

/**
 * Curated 7-screen real-Android L2 golden capture suite exercising real BloodView Vulkan +
 * Android Minikin font shaping, edge-to-edge display cutouts/system bars (Portrait + Landscape),
 * Porcelain Light, and libjchess.so JNI boot via explicit `BloodView.postEvent` config handoff,
 * two-stage `JCHESS_VRT_FRAME` readiness acknowledgement (`atlas=1` + expected sheet state),
 * and pixel-verified capture with bounded redraw recovery against SwiftShader Qsri fence timeouts.
 */
@RunWith(AndroidJUnit4::class)
class JchessGoldenVrtTest {
    private lateinit var device: UiDevice
    private val remoteDir = "/data/local/tmp/vrt-android"
    private val pkg = "io.github.jingyonglee.jchess"
    private val tag = "JchessGoldenVrt"

    private data class CaptureInspection(
        val width: Int,
        val height: Int,
        val distinctColors: Int,
        val interiorHash: Long,
    ) {
        val isNonUniform: Boolean get() = width > 0 && height > 0 && distinctColors >= 2
    }

    @Before
    fun setUp() {
        Configurator.getInstance().waitForIdleTimeout = 0L
        Configurator.getInstance().waitForSelectorTimeout = 2_000L
        device = UiDevice.getInstance(InstrumentationRegistry.getInstrumentation())
        device.executeShellCommand("rm -rf $remoteDir")
        device.executeShellCommand("mkdir -p $remoteDir")
        device.executeShellCommand("logcat -c")
        device.wakeUp()
        device.executeShellCommand("wm dismiss-keyguard")
        device.executeShellCommand("settings put secure anr_show_background 0")
        device.executeShellCommand("settings put global hide_error_dialogs 1")
        device.executeShellCommand("am broadcast -a android.intent.action.CLOSE_SYSTEM_DIALOGS")
        device.setOrientationNatural()
    }

    @After
    fun tearDown() {
        try {
            device.setOrientationNatural()
            device.unfreezeRotation()
        } catch (_: Exception) {
        }
    }

    private fun parseGen(line: String): Long {
        val m = Regex("""\|gen=(\d+)""").find(line) ?: return -1L
        return m.groupValues[1].toLongOrNull() ?: -1L
    }

    private fun parseDims(line: String): Pair<Int, Int>? {
        val m = Regex("""\|dims=(\d+)x(\d+)""").find(line) ?: return null
        val w = m.groupValues[1].toIntOrNull() ?: return null
        val h = m.groupValues[2].toIntOrNull() ?: return null
        return w to h
    }

    private fun waitForVrtFrame(
        launchId: String,
        preset: String,
        expectSheetOpen: Boolean,
        minGen: Long = 1L,
        timeoutMs: Long = 20_000L,
        requireLandscape: Boolean = false,
    ): Long {
        val wantSheet = if (expectSheetOpen) "sheet=1" else "sheet=0"
        val deadline = System.currentTimeMillis() + timeoutMs
        var lastLog = ""
        while (System.currentTimeMillis() < deadline) {
            lastLog = device.executeShellCommand("logcat -d -s jchess_inv")
            val hit = lastLog.lineSequence().lastOrNull { line ->
                val dims = parseDims(line)
                val dimsOk = dims != null && if (requireLandscape) dims.first > dims.second else dims.second > dims.first
                line.contains("JCHESS_VRT_FRAME|") &&
                    line.contains("launch=$launchId|") &&
                    line.contains("preset=$preset|") &&
                    line.contains("|atlas=1|") &&
                    line.contains("|$wantSheet|") &&
                    dimsOk &&
                    parseGen(line) >= minGen
            }
            if (hit != null) {
                // Modest settle for SwiftShader + SurfaceFlinger latch; pixel verification below
                // detects any Qsri fence timeout (black or stale frame) and triggers a fresh rebuild.
                Thread.sleep(if (expectSheetOpen) 3_500L else 2_500L)
                return parseGen(hit)
            }
            Thread.sleep(250L)
        }
        error(
            "Timed out waiting for JCHESS_VRT_FRAME(launch=$launchId, preset=$preset, atlas=1, $wantSheet, " +
                "landscape=$requireLandscape, gen>=$minGen). Recent jchess_inv logcat:\n${lastLog.takeLast(1600)}",
        )
    }

    private fun launchPreset(
        launchId: String,
        preset: String,
        expectSheetOpen: Boolean,
        freshTask: Boolean = false,
        minGen: Long = 1L,
        requireLandscape: Boolean = false,
    ): Long {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        val intent = if (freshTask) {
            (ctx.packageManager.getLaunchIntentForPackage(pkg)
                ?: error("Launch intent not found for $pkg")).apply {
                addFlags(Intent.FLAG_ACTIVITY_CLEAR_TASK or Intent.FLAG_ACTIVITY_NEW_TASK)
            }
        } else {
            Intent(ctx, MainActivity::class.java).apply {
                addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_NEW_TASK)
            }
        }
        intent.putExtra("dev_invariants", "log")
        intent.putExtra("vrt_disable_engine", true)
        intent.putExtra("vrt_state", preset)
        intent.putExtra("vrt_launch_id", launchId)
        ctx.startActivity(intent)
        return waitForVrtFrame(
            launchId,
            preset,
            expectSheetOpen,
            minGen = minGen,
            requireLandscape = requireLandscape,
        )
    }

    private fun inspectRemotePng(remotePath: String): CaptureInspection? {
        val pfd = InstrumentationRegistry.getInstrumentation().uiAutomation
            .executeShellCommand("cat $remotePath")
        val bmp = ParcelFileDescriptor.AutoCloseInputStream(pfd).use { input ->
            BitmapFactory.decodeStream(input)
        } ?: return null
        try {
            val w = bmp.width
            val h = bmp.height
            if (w <= 0 || h <= 0) return null
            val x0 = (w * 0.08).toInt().coerceIn(0, w - 1)
            val x1 = (w * 0.92).toInt().coerceIn(x0 + 1, w)
            val y0 = (h * 0.12).toInt().coerceIn(0, h - 1)
            val y1 = (h * 0.88).toInt().coerceIn(y0 + 1, h)
            val steps = 32
            val distinct = HashSet<Int>(8)
            var hash = -3750763034362895579L // FNV-1a 64-bit offset basis
            for (yi in 0 until steps) {
                val y = y0 + ((y1 - 1 - y0) * yi) / (steps - 1)
                for (xi in 0 until steps) {
                    val x = x0 + ((x1 - 1 - x0) * xi) / (steps - 1)
                    val rgb = bmp.getPixel(x, y) and 0x00FFFFFF
                    if (distinct.size < 8) {
                        distinct.add(rgb)
                    }
                    hash = (hash xor rgb.toLong()) * 1099511628211L
                }
            }
            return CaptureInspection(w, h, distinct.size, hash)
        } finally {
            bmp.recycle()
        }
    }

    private fun captureRaw(name: String): CaptureInspection? {
        val remotePath = "$remoteDir/$name.png"
        device.executeShellCommand("screencap -p $remotePath")
        Thread.sleep(300L)
        return inspectRemotePng(remotePath)
    }

    /**
     * Captures `$remoteDir/$name.png` and verifies that SwiftShader actually presented a fresh,
     * non-blank frame (not a black `colors=1` Qsri-timeout frame and not a stale duplicate of a
     * prior screen). On failure, re-submits the preset with a fresh `launch_id` to force an
     * explicit `FrameKind.Rebuild` in Blood and recaptures, up to [maxAttempts] total attempts.
     */
    private data class CaptureResult(
        val lastGen: Long,
        val interiorHash: Long,
        val activeLaunchId: String,
    )

    private fun captureVerified(
        name: String,
        launchId: String,
        preset: String,
        expectSheetOpen: Boolean,
        initialGen: Long,
        forbiddenHashes: Set<Long>,
        maxAttempts: Int = 4,
        requireLandscape: Boolean = false,
    ): CaptureResult {
        var curGen = initialGen
        var activeLaunchId = launchId
        var lastInfo: CaptureInspection? = null
        for (attempt in 0 until maxAttempts) {
            if (attempt > 0) {
                val retryId = "${launchId}_r$attempt"
                activeLaunchId = retryId
                Log.w(
                    tag,
                    "Recapturing $name (attempt ${attempt + 1}/$maxAttempts) via $retryId after " +
                        "invalid frame: $lastInfo",
                )
                Thread.sleep(1_000L)
                curGen = launchPreset(
                    retryId,
                    preset,
                    expectSheetOpen,
                    minGen = curGen + 1L,
                    requireLandscape = requireLandscape,
                )
            }
            val info = captureRaw(name)
            lastInfo = info
            val orientOk = info != null &&
                if (requireLandscape) info.width > info.height else info.height > info.width
            if (info != null && info.isNonUniform && orientOk && info.interiorHash !in forbiddenHashes) {
                Log.i(
                    tag,
                    "Verified $name on attempt ${attempt + 1}: ${info.width}x${info.height} " +
                        "colors>=${info.distinctColors} hash=${info.interiorHash}",
                )
                return CaptureResult(curGen, info.interiorHash, activeLaunchId)
            }
        }
        error(
            "Failed to capture a valid non-blank, non-stale frame for $name ($preset, landscape=$requireLandscape) " +
                "after $maxAttempts attempts. Last inspection=$lastInfo, forbiddenHashes=$forbiddenHashes",
        )
    }

    @Test
    fun captureSevenScreenAndroidGoldenSuite() {
        // Run Dark sheets first while Dark icon atlas is already warm (avoiding a 27-SVG icon
        // re-upload + full-screen sheet shadow blur in the same SwiftShader frame), then capture
        // Porcelain Light (02) and Landscape (07) on non-sheet frames.
        val seenHashes = LinkedHashSet<Long>()

        // 1. Portrait Dark Analysis (single cold task launch; reuse live Vulkan BloodView for all presets)
        val g1 = launchPreset("g01", "analysis_dark", expectSheetOpen = false, freshTask = true, minGen = 1L)
        val r1 = captureVerified("01_analysis_dark", "g01", "analysis_dark", false, g1, seenHashes)
        var lastGen = r1.lastGen
        seenHashes.add(r1.interiorHash)

        // 3. Portrait Menu Sheet + tap-scrim dismiss verification (requires fresh gen > g3)
        val g3 = launchPreset("g03", "menu_sheet", expectSheetOpen = true, minGen = lastGen + 1L)
        val r3 = captureVerified("03_menu_sheet", "g03", "menu_sheet", true, g3, seenHashes)
        lastGen = r3.lastGen
        seenHashes.add(r3.interiorHash)
        device.click(device.displayWidth / 2, 140)
        lastGen = waitForVrtFrame(r3.activeLaunchId, "menu_sheet", expectSheetOpen = false, minGen = lastGen + 1L, timeoutMs = 20_000L)
        val dismissProbe = captureRaw("_dismiss_probe")
        device.executeShellCommand("rm -f $remoteDir/_dismiss_probe.png")
        if (dismissProbe == null || !dismissProbe.isNonUniform || dismissProbe.interiorHash == r3.interiorHash) {
            Log.w(tag, "Post-dismiss probe was blank/stale ($dismissProbe); forcing clean analysis_dark redraw")
            lastGen = launchPreset("g03_dismiss", "analysis_dark", expectSheetOpen = false, minGen = lastGen + 1L)
        }

        // 4. Portrait Settings Dark
        val g4 = launchPreset("g04", "settings_dark", expectSheetOpen = true, minGen = lastGen + 1L)
        val r4 = captureVerified("04_settings_dark", "g04", "settings_dark", true, g4, seenHashes)
        lastGen = r4.lastGen
        seenHashes.add(r4.interiorHash)

        // 5. Portrait Play Setup
        val g5 = launchPreset("g05", "play_setup", expectSheetOpen = true, minGen = lastGen + 1L)
        val r5 = captureVerified("05_play_setup", "g05", "play_setup", true, g5, seenHashes)
        lastGen = r5.lastGen
        seenHashes.add(r5.interiorHash)

        // 6. Portrait Engines Sheet
        val g6 = launchPreset("g06", "engines_sheet", expectSheetOpen = true, minGen = lastGen + 1L)
        val r6 = captureVerified("06_engines_sheet", "g06", "engines_sheet", true, g6, seenHashes)
        lastGen = r6.lastGen
        seenHashes.add(r6.interiorHash)

        // 2. Portrait Porcelain Light Analysis (non-sheet frame for Dark -> Light icon atlas upload)
        val g2 = launchPreset("g02", "analysis_light", expectSheetOpen = false, minGen = lastGen + 1L)
        val r2 = captureVerified("02_analysis_light", "g02", "analysis_light", false, g2, seenHashes)
        lastGen = r2.lastGen
        seenHashes.add(r2.interiorHash)

        // 7. Landscape Analysis (real Android cutout + nav-bar insets)
        // Rotate first so BloodView receives the landscape surface before launching the preset,
        // preventing a portrait buffer from being stretched across a rotated SurfaceFlinger display.
        device.setOrientationLeft()
        Thread.sleep(500L)
        val g7 = launchPreset(
            "g07",
            "landscape_analysis",
            expectSheetOpen = false,
            minGen = lastGen + 1L,
            requireLandscape = true,
        )
        captureVerified(
            "07_landscape_analysis",
            "g07",
            "landscape_analysis",
            false,
            g7,
            seenHashes,
            requireLandscape = true,
        )
        device.setOrientationNatural()

        val logcat = device.executeShellCommand("logcat -d -s jchess_inv")
        assertFalse("Detected INVARIANT_VIOLATION in logcat", logcat.contains("INVARIANT_VIOLATION"))
        assertTrue("Expected JCHESS_VRT_FRAME acknowledgements in jchess_inv", logcat.contains("JCHESS_VRT_FRAME|"))
    }
}
