package io.github.jingyonglee.jchess

import android.view.KeyEvent
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.nio.ByteBuffer
import java.nio.ByteOrder

class HardwareInputBridgeTest {
    @Test
    fun mapsTouchMobileSafeShortcuts() {
        assertEquals(Pair(HardwareInputBridge.UI_KEY_HOME, 0), HardwareInputBridge.mapKeyShortcut(KeyEvent.KEYCODE_MOVE_HOME, 0, 0))
        assertEquals(Pair(HardwareInputBridge.UI_KEY_END, 0), HardwareInputBridge.mapKeyShortcut(KeyEvent.KEYCODE_MOVE_END, 0, 0))
        assertEquals(Pair('f'.code, 0), HardwareInputBridge.mapKeyShortcut(KeyEvent.KEYCODE_F, 0, 0))
        assertEquals(Pair('?'.code, HardwareInputBridge.UI_MOD_SHIFT), HardwareInputBridge.mapKeyShortcut(KeyEvent.KEYCODE_SLASH, KeyEvent.META_SHIFT_ON, 0))
        assertEquals(Pair('c'.code, HardwareInputBridge.UI_MOD_CMD), HardwareInputBridge.mapKeyShortcut(KeyEvent.KEYCODE_C, KeyEvent.META_CTRL_ON, 0))
        assertEquals(Pair('v'.code, HardwareInputBridge.UI_MOD_CMD), HardwareInputBridge.mapKeyShortcut(KeyEvent.KEYCODE_V, KeyEvent.META_META_ON, 0))
        assertEquals(Pair(','.code, HardwareInputBridge.UI_MOD_CMD), HardwareInputBridge.mapKeyShortcut(KeyEvent.KEYCODE_COMMA, KeyEvent.META_CTRL_ON, 0))
    }

    @Test
    fun enforcesTouchMobileModalityFirewallAndSuppressesRepeats() {
        // Desktop-only chords must NEVER leak on Android
        assertNull(HardwareInputBridge.mapKeyShortcut(KeyEvent.KEYCODE_B, KeyEvent.META_CTRL_ON, 0))
        assertNull(HardwareInputBridge.mapKeyShortcut(KeyEvent.KEYCODE_K, KeyEvent.META_CTRL_ON, 0))
        assertNull(HardwareInputBridge.mapKeyShortcut(KeyEvent.KEYCODE_F10, KeyEvent.META_SHIFT_ON, 0))
        // Repeated key presses on toggles/actions must be suppressed
        assertNull(HardwareInputBridge.mapKeyShortcut(KeyEvent.KEYCODE_F, 0, 1))
        assertNull(HardwareInputBridge.mapKeyShortcut(KeyEvent.KEYCODE_V, KeyEvent.META_CTRL_ON, 2))
    }

    @Test
    fun encodesLittleEndianPayloads() {
        val kBytes = HardwareInputBridge.encodeHwKeyPayload(HardwareInputBridge.UI_KEY_HOME, HardwareInputBridge.UI_MOD_CMD)
        val kb = ByteBuffer.wrap(kBytes).order(ByteOrder.LITTLE_ENDIAN)
        assertEquals(HardwareInputBridge.UI_KEY_HOME, kb.int)
        assertEquals(HardwareInputBridge.UI_MOD_CMD, kb.int)

        val pBytes = HardwareInputBridge.encodePointerSecPayload(
            HardwareInputBridge.PTR_PHASE_DOWN,
            HardwareInputBridge.UI_MOD_SHIFT,
            1600,
            -320,
        )
        val pb = ByteBuffer.wrap(pBytes).order(ByteOrder.LITTLE_ENDIAN)
        assertEquals(HardwareInputBridge.PTR_PHASE_DOWN, pb.int)
        assertEquals(HardwareInputBridge.UI_MOD_SHIFT, pb.int)
        assertEquals(1600, pb.int)
        assertEquals(-320, pb.int)
    }
}
