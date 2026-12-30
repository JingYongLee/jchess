package io.github.jingyonglee.jchess

import android.content.Intent
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.Configurator
import androidx.test.uiautomator.UiDevice
import java.io.File
import org.junit.After
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

/**
 * Curated 7-screen real-Android L2 golden capture suite exercising real BloodView Vulkan +
 * Android Minikin font shaping, edge-to-edge display cutouts/system bars (Portrait + Landscape),
 * Porcelain Light, and libjchess.so JNI boot via release-gated `vrt_state` presets.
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

    private fun launchPreset(preset: String, settleMs: Long = 2_500L) {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        val intent = ctx.packageManager.getLaunchIntentForPackage(pkg)
            ?: error("Launch intent not found for $pkg")
        intent.addFlags(Intent.FLAG_ACTIVITY_CLEAR_TASK or Intent.FLAG_ACTIVITY_NEW_TASK)
        intent.putExtra("dev_invariants", "log")
        intent.putExtra("vrt_disable_engine", true)
        intent.putExtra("vrt_state", preset)
        ctx.startActivity(intent)
        Thread.sleep(settleMs)
    }

    private fun capture(name: String) {
        Thread.sleep(400L)
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        val tmp = File(ctx.cacheDir, "$name.png")
        assertTrue("Failed to capture screenshot $name", device.takeScreenshot(tmp))
        assertTrue("Screenshot $name is unexpectedly small (${tmp.length()} bytes)", tmp.length() > 10_000L)
        device.executeShellCommand("cp ${tmp.absolutePath} $remoteDir/$name.png")
    }

    @Test
    fun captureEightScreenAndroidGoldenSuite() {
        // 1. Portrait Dark Analysis (warm up Vulkan shader pipeline on first launch)
        launchPreset("analysis_dark", settleMs = 4_000L)
        capture("01_analysis_dark")

        // 2. Portrait Porcelain Light Analysis
        launchPreset("analysis_light")
        capture("02_analysis_light")

        // 3. Portrait Menu Sheet + Back-key dismiss check
        launchPreset("menu_sheet")
        capture("03_menu_sheet")
        device.pressBack()
        Thread.sleep(400L)

        // 4. Portrait Settings Dark
        launchPreset("settings_dark")
        capture("04_settings_dark")

        // 5. Portrait Play Setup
        launchPreset("play_setup")
        capture("05_play_setup")

        // 6. Portrait Engines Sheet
        launchPreset("engines_sheet")
        capture("06_engines_sheet")

        // 7. Landscape Analysis (real Android cutout + nav-bar insets)
        launchPreset("landscape_analysis")
        device.setOrientationLeft()
        Thread.sleep(2_000L)
        capture("07_landscape_analysis")
        device.setOrientationNatural()

        val logcat = device.executeShellCommand("logcat -d")
        assertFalse("Detected INVARIANT_VIOLATION in logcat", logcat.contains("INVARIANT_VIOLATION"))
    }
}
