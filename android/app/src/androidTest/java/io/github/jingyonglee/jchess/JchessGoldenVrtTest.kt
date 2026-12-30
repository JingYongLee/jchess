package io.github.jingyonglee.jchess

import android.content.Intent
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.By
import androidx.test.uiautomator.Configurator
import androidx.test.uiautomator.UiDevice
import androidx.test.uiautomator.Until
import org.junit.After
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

/**
 * Focused 8-screen real-Android golden capture suite targeting behaviors that Mesa lavapipe
 * headless VRT cannot replicate: BloodView.Blending.SRGB scrims, Android Minikin font shaping,
 * real edge-to-edge display cutouts/system bars (Portrait + Landscape), Porcelain Light, and
 * actual libjchess.so JNI boot.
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
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        device.executeShellCommand("rm -rf $remoteDir && mkdir -p $remoteDir")
        device.executeShellCommand("logcat -c")
        device.wakeUp()
        device.executeShellCommand("wm dismiss-keyguard")
        device.setOrientationNatural()

        val intent = ctx.packageManager.getLaunchIntentForPackage(pkg)
            ?: error("Launch intent not found for $pkg")
        intent.addFlags(Intent.FLAG_ACTIVITY_CLEAR_TASK or Intent.FLAG_ACTIVITY_NEW_TASK)
        intent.putExtra("dev_invariants", "log")
        intent.putExtra("vrt_disable_engine", true)
        ctx.startActivity(intent)
        val deadline = System.currentTimeMillis() + 25_000L
        var menuFound = false
        while (System.currentTimeMillis() < deadline) {
            if (device.findObject(By.desc("Menu")) != null) {
                menuFound = true
                break
            }
            Thread.sleep(300L)
        }
        assertTrue("Menu virtual accessibility node did not appear", menuFound)
    }

    @After
    fun tearDown() {
        try {
            device.setOrientationNatural()
            device.unfreezeRotation()
        } catch (_: Exception) {
        }
    }

    private fun capture(name: String) {
        Thread.sleep(450L)
        val dst = "$remoteDir/$name.png"
        device.executeShellCommand("screencap -p $dst")
        val sizeStr = device.executeShellCommand("stat -c %s $dst").trim()
        val bytes = sizeStr.toLongOrNull() ?: 0L
        assertTrue("Screenshot $name is unexpectedly small ($bytes bytes)", bytes > 10_000L)
    }

    @Test
    fun captureEightScreenAndroidGoldenSuite() {
        // 1. Portrait Dark Analysis
        capture("01_portrait_analysis_dark")

        // 2. Portrait Menu Sheet (sRGB scrim)
        val menuBtn = device.wait(Until.findObject(By.desc("Menu")), 5_000L)
        assertNotNull("Menu button missing", menuBtn)
        menuBtn!!.click()
        assertNotNull("Menu sheet did not settle", device.wait(Until.findObject(By.descContains("Settings")), 5_000L))
        capture("02_portrait_menu_sheet")

        // 3. Portrait Settings Dark
        device.findObject(By.descContains("Settings"))!!.click()
        assertNotNull("Settings did not settle", device.wait(Until.findObject(By.descContains("Appearance")), 5_000L))
        capture("03_portrait_settings_dark")

        // 4. Portrait Appearance -> Toggle Light Mode
        device.findObject(By.descContains("Appearance"))!!.click()
        val lightBtn = device.wait(Until.findObject(By.descContains("Light")), 5_000L)
        if (lightBtn != null) {
            lightBtn.click()
            capture("04_portrait_appearance_light")
        }

        // 5. Return to Board in Light Mode
        device.pressBack()
        device.pressBack()
        device.pressBack()
        assertNotNull("Menu button not restored", device.wait(Until.findObject(By.desc("Menu")), 5_000L))
        capture("05_portrait_analysis_light")

        // 6. Portrait Play Setup
        device.findObject(By.desc("Menu"))!!.click()
        val playBtn = device.wait(Until.findObject(By.descContains("Play Game")), 5_000L)
        if (playBtn != null) {
            playBtn.click()
            capture("06_portrait_play_setup")
            device.pressBack()
            device.pressBack()
        } else {
            device.pressBack()
        }

        // 7. Portrait Engines Sheet
        val engPill = device.wait(Until.findObject(By.descContains("Stockfish")), 3_000L)
        if (engPill != null) {
            engPill.click()
            capture("07_portrait_engines_sheet")
            device.pressBack()
        }

        // 8. Landscape Rotation (real Android cutout + nav-bar insets)
        device.setOrientationLeft()
        device.waitForIdle(2_000L)
        capture("08_landscape_analysis")

        val logcat = device.executeShellCommand("logcat -d")
        assertFalse("Detected INVARIANT_VIOLATION in logcat", logcat.contains("INVARIANT_VIOLATION"))
    }
}
