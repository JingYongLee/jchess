package io.github.jingyonglee.jchess

import android.view.InputDevice
import android.view.KeyEvent
import android.view.MotionEvent
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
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
        assertEquals(Pair('['.code, HardwareInputBridge.UI_MOD_CMD), HardwareInputBridge.mapKeyShortcut(KeyEvent.KEYCODE_LEFT_BRACKET, KeyEvent.META_CTRL_ON, 0))
        assertEquals(Pair('['.code, HardwareInputBridge.UI_MOD_CMD), HardwareInputBridge.mapKeyShortcut(KeyEvent.KEYCODE_LEFT_BRACKET, KeyEvent.META_META_ON, 0))
    }

    @Test
    fun enforcesTouchMobileModalityFirewallAndSuppressesRepeats() {
        // Desktop-only chords must NEVER leak on Android
        assertNull(HardwareInputBridge.mapKeyShortcut(KeyEvent.KEYCODE_B, KeyEvent.META_CTRL_ON, 0))
        assertNull(HardwareInputBridge.mapKeyShortcut(KeyEvent.KEYCODE_K, KeyEvent.META_CTRL_ON, 0))
        assertNull(HardwareInputBridge.mapKeyShortcut(KeyEvent.KEYCODE_F10, KeyEvent.META_SHIFT_ON, 0))
        assertNull(HardwareInputBridge.mapKeyShortcut(KeyEvent.KEYCODE_LEFT_BRACKET, KeyEvent.META_CTRL_ON or KeyEvent.META_SHIFT_ON, 0))
        // Repeated key presses on toggles/actions must be suppressed
        assertNull(HardwareInputBridge.mapKeyShortcut(KeyEvent.KEYCODE_F, 0, 1))
        assertNull(HardwareInputBridge.mapKeyShortcut(KeyEvent.KEYCODE_V, KeyEvent.META_CTRL_ON, 2))
        assertNull(HardwareInputBridge.mapKeyShortcut(KeyEvent.KEYCODE_LEFT_BRACKET, KeyEvent.META_CTRL_ON, 1))
    }

    @Test
    fun shortcutGroupsOmitDesktopOnlyShortcutsAndIncludeSheetBack() {
        val groups = HardwareInputBridge.shortcutGroupSpecs()
        assertEquals(2, groups.size)
        val allItems = groups.flatMap { it.items }
        assertTrue(allItems.isNotEmpty())
        for (group in groups) {
            assertTrue(group.labelResId != 0)
            assertTrue(group.fallbackLabel.isNotBlank())
            for (item in group.items) {
                assertTrue(item.labelResId != 0)
                assertTrue(item.fallbackLabel.isNotBlank())
            }
        }
        // TouchMobile firewall: Ctrl+B, Ctrl+K, Shift+F10 must never be advertised
        assertFalse(allItems.any { it.keyCode == KeyEvent.KEYCODE_B && (it.modifiers and KeyEvent.META_CTRL_ON) != 0 })
        assertFalse(allItems.any { it.keyCode == KeyEvent.KEYCODE_K && (it.modifiers and KeyEvent.META_CTRL_ON) != 0 })
        assertFalse(allItems.any { it.keyCode == KeyEvent.KEYCODE_F10 && (it.modifiers and KeyEvent.META_SHIFT_ON) != 0 })
        // Ctrl+[ (SheetBack) must be advertised
        assertTrue(allItems.any { it.keyCode == KeyEvent.KEYCODE_LEFT_BRACKET && it.modifiers == KeyEvent.META_CTRL_ON })
    }

    @Test
    fun suppressesDiscreteActionKeyRepeatsWhilePreservingMoveStepping() {
        // Discrete action/focus keys suppress OS auto-repeat when editor is not focused
        assertTrue(HardwareInputBridge.shouldSuppressRepeatKey(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_SPACE, 1, editorFocused = false))
        assertTrue(HardwareInputBridge.shouldSuppressRepeatKey(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_ENTER, 2, editorFocused = false))
        assertTrue(HardwareInputBridge.shouldSuppressRepeatKey(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_NUMPAD_ENTER, 1, editorFocused = false))
        assertTrue(HardwareInputBridge.shouldSuppressRepeatKey(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_TAB, 1, editorFocused = false))
        assertTrue(HardwareInputBridge.shouldSuppressRepeatKey(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_ESCAPE, 1, editorFocused = false))

        // Initial press (repeatCount == 0) and ACTION_UP are never suppressed
        assertFalse(HardwareInputBridge.shouldSuppressRepeatKey(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_SPACE, 0, editorFocused = false))
        assertFalse(HardwareInputBridge.shouldSuppressRepeatKey(KeyEvent.ACTION_UP, KeyEvent.KEYCODE_SPACE, 1, editorFocused = false))

        // Native editor focus always preserves repeat behavior
        assertFalse(HardwareInputBridge.shouldSuppressRepeatKey(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_SPACE, 1, editorFocused = true))
        assertFalse(HardwareInputBridge.shouldSuppressRepeatKey(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_ENTER, 1, editorFocused = true))

        // DPAD_LEFT / DPAD_RIGHT repeats are strictly preserved for move stepping
        assertFalse(HardwareInputBridge.shouldSuppressRepeatKey(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_DPAD_LEFT, 3, editorFocused = false))
        assertFalse(HardwareInputBridge.shouldSuppressRepeatKey(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_DPAD_RIGHT, 3, editorFocused = false))
        assertFalse(HardwareInputBridge.shouldSuppressRepeatKey(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_MOVE_HOME, 1, editorFocused = false))
        assertFalse(HardwareInputBridge.shouldSuppressRepeatKey(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_MOVE_END, 1, editorFocused = false))
    }

    @Test
    fun guardsSecondaryPointerInterceptionByEditorAndToolSource() {
        // Mouse & stylus secondary clicks are intercepted when no editor is focused/targeted
        assertTrue(
            HardwareInputBridge.shouldInterceptSecondaryPointer(
                source = InputDevice.SOURCE_MOUSE,
                toolType = MotionEvent.TOOL_TYPE_MOUSE,
                editorFocused = false,
                pointerOverFocusedEditor = false,
            ),
        )
        assertTrue(
            HardwareInputBridge.shouldInterceptSecondaryPointer(
                source = InputDevice.SOURCE_STYLUS,
                toolType = MotionEvent.TOOL_TYPE_STYLUS,
                editorFocused = false,
                pointerOverFocusedEditor = false,
            ),
        )
        assertTrue(
            HardwareInputBridge.shouldInterceptSecondaryPointer(
                source = InputDevice.SOURCE_MOUSE,
                toolType = MotionEvent.TOOL_TYPE_UNKNOWN,
                editorFocused = false,
                pointerOverFocusedEditor = false,
            ),
        )

        // Editor focus or targeting a focused EditText bypasses interception
        assertFalse(
            HardwareInputBridge.shouldInterceptSecondaryPointer(
                source = InputDevice.SOURCE_MOUSE,
                toolType = MotionEvent.TOOL_TYPE_MOUSE,
                editorFocused = true,
                pointerOverFocusedEditor = false,
            ),
        )
        assertFalse(
            HardwareInputBridge.shouldInterceptSecondaryPointer(
                source = InputDevice.SOURCE_MOUSE,
                toolType = MotionEvent.TOOL_TYPE_MOUSE,
                editorFocused = false,
                pointerOverFocusedEditor = true,
            ),
        )

        // Finger touch and non-mouse/stylus touchscreen events are never intercepted
        assertFalse(
            HardwareInputBridge.shouldInterceptSecondaryPointer(
                source = InputDevice.SOURCE_TOUCHSCREEN,
                toolType = MotionEvent.TOOL_TYPE_FINGER,
                editorFocused = false,
                pointerOverFocusedEditor = false,
            ),
        )
        assertFalse(
            HardwareInputBridge.shouldInterceptSecondaryPointer(
                source = InputDevice.SOURCE_MOUSE,
                toolType = MotionEvent.TOOL_TYPE_FINGER,
                editorFocused = false,
                pointerOverFocusedEditor = false,
            ),
        )
        assertFalse(
            HardwareInputBridge.shouldInterceptSecondaryPointer(
                source = InputDevice.SOURCE_TOUCHSCREEN,
                toolType = MotionEvent.TOOL_TYPE_UNKNOWN,
                editorFocused = false,
                pointerOverFocusedEditor = false,
            ),
        )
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
