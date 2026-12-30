package io.github.jingyonglee.jchess

import android.content.Intent
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.rules.ActivityScenarioRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.Configurator
import androidx.test.uiautomator.UiDevice
import androidx.window.layout.FoldingFeature
import androidx.window.testing.layout.FoldingFeature as TestFoldingFeature
import androidx.window.testing.layout.TestWindowLayoutInfo
import androidx.window.testing.layout.WindowLayoutInfoPublisherRule
import org.junit.Assert.assertFalse
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.RuleChain
import org.junit.runner.RunWith

/**
 * L2 Android Foldable instrumentation test exercising Jetpack WindowManager
 * `WindowLayoutInfoPublisherRule` Book (vertical separating hinge), Tabletop (horizontal
 * separating hinge), and Flat posture transitions on a live `MainActivity` + `BloodView`.
 * Captures screenshots into `/data/local/tmp/vrt-android-fold/` (separate from standard goldens).
 */
@RunWith(AndroidJUnit4::class)
class JchessFoldableVrtTest {
    private val publisherRule = WindowLayoutInfoPublisherRule()
    private val activityRule = ActivityScenarioRule<MainActivity>(
        Intent(ApplicationProvider.getApplicationContext(), MainActivity::class.java).apply {
            putExtra("dev_invariants", "log")
            putExtra("vrt_disable_engine", true)
            putExtra("vrt_state", "analysis_dark")
            putExtra("vrt_launch_id", "fold01")
        },
    )

    @get:Rule
    val ruleChain: RuleChain = RuleChain.outerRule(publisherRule).around(activityRule)

    private lateinit var device: UiDevice
    private val remoteDir = "/data/local/tmp/vrt-android-fold"

    @Before
    fun setUp() {
        Configurator.getInstance().waitForIdleTimeout = 0L
        device = UiDevice.getInstance(InstrumentationRegistry.getInstrumentation())
        device.executeShellCommand("rm -rf $remoteDir")
        device.executeShellCommand("mkdir -p $remoteDir")
        device.wakeUp()
        device.executeShellCommand("wm dismiss-keyguard")
    }

    private fun waitForAtlasReady(timeoutMs: Long = 12_000L) {
        val deadline = System.currentTimeMillis() + timeoutMs
        while (System.currentTimeMillis() < deadline) {
            val log = device.executeShellCommand("logcat -d -s JChess")
            if (log.contains("JCHESS_VRT_FRAME|launch=fold01|") && log.contains("|atlas=1|")) {
                Thread.sleep(400L)
                return
            }
            Thread.sleep(250L)
        }
    }

    @Test
    fun captureFoldablePosturesViaWindowLayoutPublisher() {
        waitForAtlasReady()
        device.executeShellCommand("screencap -p $remoteDir/01_fold_flat.png")

        activityRule.scenario.onActivity { activity ->
            val tabletopFeature = TestFoldingFeature(
                activity = activity,
                orientation = FoldingFeature.Orientation.HORIZONTAL,
                state = FoldingFeature.State.HALF_OPENED,
                size = 32,
            )
            publisherRule.overrideWindowLayoutInfo(TestWindowLayoutInfo(listOf(tabletopFeature)))
        }
        Thread.sleep(900L)
        device.executeShellCommand("screencap -p $remoteDir/02_fold_tabletop.png")

        activityRule.scenario.onActivity { activity ->
            val bookFeature = TestFoldingFeature(
                activity = activity,
                orientation = FoldingFeature.Orientation.VERTICAL,
                state = FoldingFeature.State.HALF_OPENED,
                size = 32,
            )
            publisherRule.overrideWindowLayoutInfo(TestWindowLayoutInfo(listOf(bookFeature)))
        }
        Thread.sleep(900L)
        device.executeShellCommand("screencap -p $remoteDir/03_fold_book.png")

        // Return to Flat
        publisherRule.overrideWindowLayoutInfo(TestWindowLayoutInfo(emptyList()))
        Thread.sleep(700L)

        val logcat = device.executeShellCommand("logcat -d")
        assertFalse("Detected INVARIANT_VIOLATION in foldable test", logcat.contains("INVARIANT_VIOLATION"))
    }
}
