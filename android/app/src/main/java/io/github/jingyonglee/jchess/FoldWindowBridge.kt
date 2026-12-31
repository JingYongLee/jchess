package io.github.jingyonglee.jchess

import android.app.Activity
import android.graphics.Rect
import android.view.View
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.window.layout.FoldingFeature
import androidx.window.layout.WindowLayoutInfo
import androidx.window.layout.WindowMetricsCalculator
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.concurrent.atomic.AtomicLong
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt
import org.bloodlang.ui.BloodView

/**
 * Bridges Jetpack WindowManager (`WindowInfoTracker` + `WindowMetricsCalculator`) and
 * `WindowInsetsCompat` into JChess's atomic 56-byte LE `FoldWindowSnapshot` delivered
 * via `BloodView.postEvent(1, payload)` (zero Blood SDK shim edits).
 */
class FoldWindowBridge(
    private val activity: Activity,
    private val bloodView: BloodView,
) {
    private val revisionGen = AtomicLong(0L)
    @Volatile private var lastLayoutInfo: WindowLayoutInfo? = null
    @Volatile private var lastEncoded: ByteArray? = null

    fun onWindowLayoutInfo(info: WindowLayoutInfo) {
        lastLayoutInfo = info
        pushCurrent(force = false)
    }

    fun pushCurrent(force: Boolean = false): Boolean {
        if (!bloodView.isAttachedToWindow) return false
        val density = max(0.5f, activity.resources.displayMetrics.density)
        val metrics = WindowMetricsCalculator.getOrCreate().computeCurrentWindowMetrics(activity)
        val bounds = metrics.bounds
        val wDp = max(1f, bounds.width() / density)
        val hDp = max(1f, bounds.height() / density)

        val rootInsets = ViewCompat.getRootWindowInsets(bloodView)
        val sys = rootInsets?.getInsets(
            WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout(),
        )
        val ime = rootInsets?.getInsets(WindowInsetsCompat.Type.ime())
        val inLeft = (sys?.left ?: 0) / density
        val inTop = (sys?.top ?: 0) / density
        val inRight = (sys?.right ?: 0) / density
        val inBottom = (sys?.bottom ?: 0) / density
        val imeBottom = (ime?.bottom ?: 0) / density

        val fold = extractFoldGeometry(lastLayoutInfo, bounds, density)
        val nextRev = revisionGen.incrementAndGet()
        val payload = encodeFoldSnapshotLe56(
            revision = nextRev,
            widthDp = wDp,
            heightDp = hDp,
            insetLeftDp = inLeft,
            insetTopDp = inTop,
            insetRightDp = inRight,
            insetBottomDp = inBottom,
            imeBottomDp = imeBottom,
            posture = fold.posture,
            hingeAxis = fold.axis,
            hingeOcclusion = fold.occlusion,
            hingeX = fold.x,
            hingeY = fold.y,
            hingeW = fold.w,
            hingeH = fold.h,
        )
        // Skip duplicate non-forced frames (compare bytes [8..56], ignoring revision)
        val prev = lastEncoded
        if (!force && prev != null && prev.size == payload.size) {
            var same = true
            for (i in 8 until payload.size) {
                if (prev[i] != payload[i]) {
                    same = false
                    break
                }
            }
            if (same) return false
        }
        val ok = bloodView.postEvent(EVENT_CODE_FOLD_WINDOW, payload)
        if (ok) {
            lastEncoded = payload
            bloodView.requestFrame()
        }
        return ok
    }

    fun attachInsetsListener(view: View) {
        ViewCompat.setOnApplyWindowInsetsListener(view) { v, insets ->
            pushCurrent(force = false)
            ViewCompat.onApplyWindowInsets(v, insets)
        }
    }

    data class FoldGeometry(
        val posture: Int,
        val axis: Int,
        val occlusion: Int,
        val x: Float,
        val y: Float,
        val w: Float,
        val h: Float,
    )

    companion object {
        const val EVENT_CODE_FOLD_WINDOW = 1
        const val EVENT_CODE_HOST_CONFIG = 2
        const val EVENT_CODE_CAPTURE_REQ = 3

        const val POSTURE_FLAT = 0
        const val POSTURE_BOOK = 1
        const val POSTURE_TABLETOP = 2

        const val AXIS_NONE = 0
        const val AXIS_VERTICAL = 1
        const val AXIS_HORIZONTAL = 2

        const val OCCLUSION_NONE = 0
        const val OCCLUSION_SOFT = 1
        const val OCCLUSION_SEPARATING = 2

        /**
         * Clamps Jetpack WindowManager's already window-local `FoldingFeature.bounds`
         * against `[0..windowWidthPx, 0..windowHeightPx]`, preserving exact hinge position
         * in multi-window / DeX sessions with non-zero screen origins.
         */
        fun clipLocalHingeRectPx(
            featureLeft: Int,
            featureTop: Int,
            featureRight: Int,
            featureBottom: Int,
            windowWidthPx: Int,
            windowHeightPx: Int,
        ): IntArray {
            val left = max(0, featureLeft)
            val top = max(0, featureTop)
            val right = min(max(0, windowWidthPx), featureRight)
            val bottom = min(max(0, windowHeightPx), featureBottom)
            return intArrayOf(left, top, max(0, right - left), max(0, bottom - top))
        }

        fun extractFoldGeometry(
            info: WindowLayoutInfo?,
            windowBoundsPx: Rect,
            density: Float,
        ): FoldGeometry {
            val feature = info?.displayFeatures
                ?.filterIsInstance<FoldingFeature>()
                ?.firstOrNull()
                ?: return FoldGeometry(POSTURE_FLAT, AXIS_NONE, OCCLUSION_NONE, 0f, 0f, 0f, 0f)

            val fb = feature.bounds
            val clipped = clipLocalHingeRectPx(
                fb.left,
                fb.top,
                fb.right,
                fb.bottom,
                windowBoundsPx.width(),
                windowBoundsPx.height(),
            )
            val localLeft = clipped[0]
            val localTop = clipped[1]
            val localW = clipped[2]
            val localH = clipped[3]

            val axis = when (feature.orientation) {
                FoldingFeature.Orientation.VERTICAL -> AXIS_VERTICAL
                FoldingFeature.Orientation.HORIZONTAL -> AXIS_HORIZONTAL
                else -> AXIS_NONE
            }
            val occlusion = if (feature.isSeparating) {
                OCCLUSION_SEPARATING
            } else if (feature.occlusionType == FoldingFeature.OcclusionType.FULL) {
                OCCLUSION_SEPARATING
            } else {
                OCCLUSION_SOFT
            }
            val posture = if (feature.state == FoldingFeature.State.HALF_OPENED && occlusion == OCCLUSION_SEPARATING) {
                when (axis) {
                    AXIS_VERTICAL -> POSTURE_BOOK
                    AXIS_HORIZONTAL -> POSTURE_TABLETOP
                    else -> POSTURE_FLAT
                }
            } else if (occlusion == OCCLUSION_SEPARATING && (localW > 0 || localH > 0)) {
                when (axis) {
                    AXIS_VERTICAL -> POSTURE_BOOK
                    AXIS_HORIZONTAL -> POSTURE_TABLETOP
                    else -> POSTURE_FLAT
                }
            } else {
                POSTURE_FLAT
            }
            return FoldGeometry(
                posture = posture,
                axis = axis,
                occlusion = occlusion,
                x = localLeft / density,
                y = localTop / density,
                w = localW / density,
                h = localH / density,
            )
        }

        private fun dpToFixed16(dp: Float): Int = (dp * 16f).roundToInt()

        fun encodeFoldSnapshotLe56(
            revision: Long,
            widthDp: Float,
            heightDp: Float,
            insetLeftDp: Float,
            insetTopDp: Float,
            insetRightDp: Float,
            insetBottomDp: Float,
            imeBottomDp: Float,
            posture: Int,
            hingeAxis: Int,
            hingeOcclusion: Int,
            hingeX: Float,
            hingeY: Float,
            hingeW: Float,
            hingeH: Float,
        ): ByteArray {
            val flags = (posture and 3) or ((hingeAxis and 3) shl 2) or ((hingeOcclusion and 3) shl 4)
            return ByteBuffer.allocate(56)
                .order(ByteOrder.LITTLE_ENDIAN)
                .putLong(revision)
                .putInt(dpToFixed16(widthDp))
                .putInt(dpToFixed16(heightDp))
                .putInt(dpToFixed16(insetLeftDp))
                .putInt(dpToFixed16(insetTopDp))
                .putInt(dpToFixed16(insetRightDp))
                .putInt(dpToFixed16(insetBottomDp))
                .putInt(dpToFixed16(imeBottomDp))
                .putInt(flags)
                .putInt(dpToFixed16(hingeX))
                .putInt(dpToFixed16(hingeY))
                .putInt(dpToFixed16(hingeW))
                .putInt(dpToFixed16(hingeH))
                .array()
        }
    }
}
