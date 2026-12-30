package io.github.jingyonglee.jchess

import java.nio.ByteBuffer
import java.nio.ByteOrder
import org.junit.Assert.assertEquals
import org.junit.Test

class FoldWindowBridgeTest {
    @Test
    fun encodeFoldSnapshotLe56RoundTripsFields() {
        val bytes = FoldWindowBridge.encodeFoldSnapshotLe56(
            revision = 42L,
            widthDp = 712f,
            heightDp = 840f,
            insetLeftDp = 0f,
            insetTopDp = 28f,
            insetRightDp = 0f,
            insetBottomDp = 20f,
            imeBottomDp = 0f,
            posture = FoldWindowBridge.POSTURE_BOOK,
            hingeAxis = FoldWindowBridge.AXIS_VERTICAL,
            hingeOcclusion = FoldWindowBridge.OCCLUSION_SEPARATING,
            hingeX = 340f,
            hingeY = 0f,
            hingeW = 32f,
            hingeH = 840f,
        )
        assertEquals(56, bytes.size)
        val bb = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN)
        assertEquals(42L, bb.long)
        assertEquals(712 * 16, bb.int)
        assertEquals(840 * 16, bb.int)
        assertEquals(0, bb.int)
        assertEquals(28 * 16, bb.int)
        assertEquals(0, bb.int)
        assertEquals(20 * 16, bb.int)
        assertEquals(0, bb.int)
        val flags = bb.int
        assertEquals(FoldWindowBridge.POSTURE_BOOK, flags and 3)
        assertEquals(FoldWindowBridge.AXIS_VERTICAL, (flags shr 2) and 3)
        assertEquals(FoldWindowBridge.OCCLUSION_SEPARATING, (flags shr 4) and 3)
        assertEquals(340 * 16, bb.int)
        assertEquals(0, bb.int)
        assertEquals(32 * 16, bb.int)
        assertEquals(840 * 16, bb.int)
    }

    @Test
    fun encodeTabletopFlagsDistinctFromBookAndFlat() {
        val bytes = FoldWindowBridge.encodeFoldSnapshotLe56(
            revision = 7L,
            widthDp = 712f,
            heightDp = 840f,
            insetLeftDp = 0f,
            insetTopDp = 24f,
            insetRightDp = 0f,
            insetBottomDp = 20f,
            imeBottomDp = 260f,
            posture = FoldWindowBridge.POSTURE_TABLETOP,
            hingeAxis = FoldWindowBridge.AXIS_HORIZONTAL,
            hingeOcclusion = FoldWindowBridge.OCCLUSION_SEPARATING,
            hingeX = 0f,
            hingeY = 404f,
            hingeW = 712f,
            hingeH = 32f,
        )
        val bb = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN)
        assertEquals(7L, bb.long)
        bb.position(32)
        assertEquals(260 * 16, bb.int)
        val flags = bb.int
        assertEquals(FoldWindowBridge.POSTURE_TABLETOP, flags and 3)
        assertEquals(FoldWindowBridge.AXIS_HORIZONTAL, (flags shr 2) and 3)
        assertEquals(FoldWindowBridge.OCCLUSION_SEPARATING, (flags shr 4) and 3)
    }
}
