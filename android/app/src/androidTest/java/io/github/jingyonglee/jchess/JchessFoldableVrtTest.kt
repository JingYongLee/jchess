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

    private fun parseGen(line: String): Long {
        val m = Regex("""\|gen=(\d+)""").find(line) ?: return -1L
        return m.groupValues[1].toLongOrNull() ?: -1L
    }

    private fun waitForPostureFrame(
        wantPosture: String,
        minGen: Long = 1L,
        timeoutMs: Long = 12_000L,
    ): Long {
        val deadline = System.currentTimeMillis() + timeoutMs
        var lastLog = ""
        while (System.currentTimeMillis() < deadline) {
            lastLog = device.executeShellCommand("logcat -d -s jchess_inv")
            val hit = lastLog.lineSequence().lastOrNull { line ->
                line.contains("JCHESS_VRT_FRAME|") &&
                    line.contains("launch=fold01|") &&
                    line.contains("|posture=$wantPosture|") &&
                    line.contains("|atlas=1|") &&
                    parseGen(line) >= minGen
            }
            if (hit != null) {
                // Allow SwiftShader software Vulkan (~4-4.5s Qsri fence on CI) + SurfaceFlinger to latch the posture buffer
                Thread.sleep(5_000L)
                return parseGen(hit)
            }
            Thread.sleep(250L)
        }
        error(
            "Timed out waiting for foldable JCHESS_VRT_FRAME(posture=$wantPosture, atlas=1, gen>=$minGen). " +
                "Recent jchess_inv logcat:\n${lastLog.takeLast(1600)}",
        )
    }

    @Test
    fun captureFoldablePosturesViaWindowLayoutPublisher() {
        val gFlat = waitForPostureFrame("Flat", minGen = 1L)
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
        val gTabletop = waitForPostureFrame("Tabletop", minGen = gFlat + 1L)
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
        val gBook = waitForPostureFrame("Book", minGen = gTabletop + 1L)
        device.executeShellCommand("screencap -p $remoteDir/03_fold_book.png")

        // Return to Flat and assert fresh frame
        publisherRule.overrideWindowLayoutInfo(TestWindowLayoutInfo(emptyList()))
        waitForPostureFrame("Flat", minGen = gBook + 1L)

        val logcat = device.executeShellCommand("logcat -d -s jchess_inv")
        assertFalse("Detected INVARIANT_VIOLATION in foldable test", logcat.contains("INVARIANT_VIOLATION"))
    }
}
