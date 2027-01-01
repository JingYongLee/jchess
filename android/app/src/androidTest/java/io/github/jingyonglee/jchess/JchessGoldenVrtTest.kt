package io.github.jingyonglee.jchess

import android.content.Intent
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
 * Porcelain Light, and libjchess.so JNI boot via explicit `BloodView.postEvent` config handoff
 * and two-stage `JCHESS_VRT_FRAME` readiness acknowledgement (`atlas=1` + expected sheet state).
 */
@RunWith(AndroidJUnit4::class)
class JchessGoldenVrtTest {
    private lateinit var device: UiDevice
    private val remoteDir = "/data/local/tmp/vrt-android"
    private val pkg = "io.github.jingyonglee.jchess"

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

    private fun waitForVrtFrame(
        launchId: String,
        preset: String,
        expectSheetOpen: Boolean,
        minGen: Long = 1L,
        timeoutMs: Long = 20_000L,
    ): Long {
        val wantSheet = if (expectSheetOpen) "sheet=1" else "sheet=0"
        val deadline = System.currentTimeMillis() + timeoutMs
        var lastLog = ""
        while (System.currentTimeMillis() < deadline) {
            lastLog = device.executeShellCommand("logcat -d -s jchess_inv")
            val hit = lastLog.lineSequence().lastOrNull { line ->
                line.contains("JCHESS_VRT_FRAME|") &&
                    line.contains("launch=$launchId|") &&
                    line.contains("preset=$preset|") &&
                    line.contains("|atlas=1|") &&
                    line.contains("|$wantSheet|") &&
                    parseGen(line) >= minGen
            }
            if (hit != null) {
                // Allow SwiftShader software Vulkan + SurfaceFlinger to finish rasterizing & latch the buffer.
                // Sheet frames (backdrop blur + scrim) need extra software-Vulkan pipeline/raster settle time on CI.
                Thread.sleep(if (expectSheetOpen) 8_000L else 5_500L)
                return parseGen(hit)
            }
            Thread.sleep(250L)
        }
        error(
            "Timed out waiting for JCHESS_VRT_FRAME(launch=$launchId, preset=$preset, atlas=1, $wantSheet, gen>=$minGen). " +
                "Recent jchess_inv logcat:\n${lastLog.takeLast(1600)}",
        )
    }

    private fun launchPreset(
        launchId: String,
        preset: String,
        expectSheetOpen: Boolean,
        freshTask: Boolean = false,
        minGen: Long = 1L,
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
        return waitForVrtFrame(launchId, preset, expectSheetOpen, minGen = minGen)
    }

    private fun capture(name: String) {
        device.executeShellCommand("screencap -p $remoteDir/$name.png")
        Thread.sleep(500L)
    }

    @Test
    fun captureSevenScreenAndroidGoldenSuite() {
        // Run Dark sheets first while Dark icon atlas is already warm (avoiding a 27-SVG icon
        // re-upload + full-screen sheet shadow blur in the same SwiftShader frame), then capture
        // Porcelain Light (02) and Landscape (07) on non-sheet frames.

        // 1. Portrait Dark Analysis (single cold task launch; reuse live Vulkan BloodView for all presets)
        var lastGen = launchPreset("g01", "analysis_dark", expectSheetOpen = false, freshTask = true, minGen = 1L)
        capture("01_analysis_dark")

        // 3. Portrait Menu Sheet + tap-scrim dismiss verification (requires fresh gen > g3)
        val g3 = launchPreset("g03", "menu_sheet", expectSheetOpen = true, minGen = lastGen + 1L)
        capture("03_menu_sheet")
        device.click(device.displayWidth / 2, 140)
        lastGen = waitForVrtFrame("g03", "menu_sheet", expectSheetOpen = false, minGen = g3 + 1L, timeoutMs = 20_000L)
        Thread.sleep(1_000L)

        // 4. Portrait Settings Dark
        lastGen = launchPreset("g04", "settings_dark", expectSheetOpen = true, minGen = lastGen + 1L)
        capture("04_settings_dark")

        // 5. Portrait Play Setup
        lastGen = launchPreset("g05", "play_setup", expectSheetOpen = true, minGen = lastGen + 1L)
        capture("05_play_setup")

        // 6. Portrait Engines Sheet
        lastGen = launchPreset("g06", "engines_sheet", expectSheetOpen = true, minGen = lastGen + 1L)
        capture("06_engines_sheet")

        // 2. Portrait Porcelain Light Analysis (non-sheet frame for Dark -> Light icon atlas upload)
        lastGen = launchPreset("g02", "analysis_light", expectSheetOpen = false, minGen = lastGen + 1L)
        capture("02_analysis_light")

        // 7. Landscape Analysis (real Android cutout + nav-bar insets)
        val g7 = launchPreset("g07", "landscape_analysis", expectSheetOpen = false, minGen = lastGen + 1L)
        device.setOrientationLeft()
        waitForVrtFrame("g07", "landscape_analysis", expectSheetOpen = false, minGen = g7 + 1L, timeoutMs = 8_000L)
        capture("07_landscape_analysis")
        device.setOrientationNatural()

        val logcat = device.executeShellCommand("logcat -d -s jchess_inv")
        assertFalse("Detected INVARIANT_VIOLATION in logcat", logcat.contains("INVARIANT_VIOLATION"))
        assertTrue("Expected JCHESS_VRT_FRAME acknowledgements in jchess_inv", logcat.contains("JCHESS_VRT_FRAME|"))
    }
}
