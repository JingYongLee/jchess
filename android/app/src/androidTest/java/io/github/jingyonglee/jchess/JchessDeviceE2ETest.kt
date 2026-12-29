package io.github.jingyonglee.jchess

import android.content.Intent
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.By
import androidx.test.uiautomator.UiDevice
import androidx.test.uiautomator.Until
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class JchessDeviceE2ETest {
    private lateinit var device: UiDevice
    private val pkg = "io.github.jingyonglee.jchess"

    @Before
    fun launchApp() {
        device = UiDevice.getInstance(InstrumentationRegistry.getInstrumentation())
        device.executeShellCommand("logcat -c")
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        val intent = ctx.packageManager.getLaunchIntentForPackage(pkg)
            ?: error("Launch intent not found for $pkg")
        intent.addFlags(Intent.FLAG_ACTIVITY_CLEAR_TASK or Intent.FLAG_ACTIVITY_NEW_TASK)
        intent.putExtra("dev_invariants", "log")
        ctx.startActivity(intent)
        assertTrue("App did not appear on screen", device.wait(Until.hasObject(By.pkg(pkg).depth(0)), 10_000L))
        // Wait for BloodView virtual accessibility tree to project
        assertNotNull(
            "Menu virtual accessibility node did not appear (check blood_android_reader export)",
            device.wait(Until.findObject(By.desc("Menu")), 8_000L),
        )
    }

    @Test
    fun coldLaunchMenuToSettingsAndZeroInvariantViolations() {
        // 1. Open Menu via BloodView virtual accessibility node
        val menuBtn = device.wait(Until.findObject(By.desc("Menu")), 5_000L)
        assertNotNull("Menu button missing in accessibility tree", menuBtn)
        menuBtn!!.click()

        // 2. Verify Menu sheet content appears via virtual a11y nodes (ticks-only animation settle)
        val playTile = device.wait(Until.findObject(By.descContains("Play")), 5_000L)
        assertNotNull("Menu sheet did not settle after tapping Menu", playTile)

        // 3. Settings is immediately reachable in the compact Menu without scrolling
        val settingsRow = device.wait(Until.findObject(By.descContains("Settings")), 5_000L)
        assertNotNull("Settings row missing in compact Menu", settingsRow)
        settingsRow!!.click()

        // 4. Verify Settings settles with top Lichess section visible (scroll_y == 0)
        val lichessHeader = device.wait(Until.findObject(By.descContains("Lichess")), 5_000L)
        assertNotNull("Settings top Lichess section not visible after Menu -> Settings transition", lichessHeader)

        // 5. First Back pops Settings -> Menu (revealing Play Game); second Back closes Menu
        device.pressBack()
        assertNotNull("Play Game in Menu not restored after first Back from Settings", device.wait(Until.findObject(By.descContains("Play Game")), 5_000L))
        device.pressBack()
        assertNotNull("Menu button not restored after second Back", device.wait(Until.findObject(By.desc("Menu")), 5_000L))

        // 6. Assert zero INVARIANT_VIOLATION lines in logcat
        val logcat = device.executeShellCommand("logcat -d")
        assertFalse("Detected INVARIANT_VIOLATION in logcat", logcat.contains("INVARIANT_VIOLATION"))
    }
}
