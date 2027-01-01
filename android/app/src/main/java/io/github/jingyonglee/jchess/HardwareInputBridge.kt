package io.github.jingyonglee.jchess

import android.content.Context
import android.view.InputDevice
import android.view.KeyEvent
import android.view.KeyboardShortcutGroup
import android.view.KeyboardShortcutInfo
import android.view.MotionEvent
import java.nio.ByteBuffer
import java.nio.ByteOrder

/**
 * Pure, zero-shim-edit hardware keyboard & secondary pointer bridge for Android tablets,
 * foldables, ChromeOS, and Samsung DeX (`BloodView.postEvent(EV_EXTERNAL, ...)`).
 *
 * Strictly enforces the TouchMobile modality firewall: Desktop-only chrome chords
 * (`Ctrl+B`, `Ctrl+K`, `Shift+F10`) are never forwarded on Android.
 */
object HardwareInputBridge {
    const val EVENT_CODE_HW_KEY = 4
    const val EVENT_CODE_POINTER_SEC = 5

    // Blood 0.0.30 `ui.engine` host key & modifier constants
    const val UI_KEY_HOME = 63273
    const val UI_KEY_END = 63275

    const val UI_MOD_CMD = 1
    const val UI_MOD_SHIFT = 2
    const val UI_MOD_ALT = 4

    const val PTR_PHASE_DOWN = 0
    const val PTR_PHASE_MOVE = 1
    const val PTR_PHASE_UP = 2
    const val PTR_PHASE_CANCEL = 3

    data class ShortcutSpec(
        val labelResId: Int,
        val fallbackLabel: String,
        val keyCode: Int,
        val modifiers: Int,
    )

    data class ShortcutGroupSpec(
        val labelResId: Int,
        val fallbackLabel: String,
        val items: List<ShortcutSpec>,
    )

    /**
     * Maps an Android hardware key press to `(uiKey, uiMods)` for TouchMobile-safe shortcuts,
     * or returns `null` when the key should pass through unhandled (or is blocked by the
     * TouchMobile modality firewall).
     */
    fun mapKeyShortcut(keyCode: Int, metaState: Int, repeatCount: Int): Pair<Int, Int>? {
        val hasCmd = (metaState and (KeyEvent.META_CTRL_ON or KeyEvent.META_META_ON)) != 0
        val hasShift = (metaState and KeyEvent.META_SHIFT_ON) != 0
        val hasAlt = (metaState and KeyEvent.META_ALT_ON) != 0

        // Suppress key repeats on toggle/action chords to prevent rapid flicker or duplicate clipboard I/O.
        if (repeatCount > 0 && keyCode != KeyEvent.KEYCODE_MOVE_HOME && keyCode != KeyEvent.KEYCODE_MOVE_END) {
            return null
        }

        if (hasCmd && !hasAlt) {
            val mods = UI_MOD_CMD or (if (hasShift) UI_MOD_SHIFT else 0)
            return when (keyCode) {
                KeyEvent.KEYCODE_C -> if (!hasShift) Pair('c'.code, mods) else null
                KeyEvent.KEYCODE_V -> if (!hasShift) Pair('v'.code, mods) else null
                KeyEvent.KEYCODE_Z -> if (!hasShift) Pair('z'.code, mods) else null
                KeyEvent.KEYCODE_R -> if (!hasShift) Pair('r'.code, mods) else null
                KeyEvent.KEYCODE_COMMA -> if (!hasShift) Pair(','.code, mods) else null
                KeyEvent.KEYCODE_LEFT_BRACKET -> if (!hasShift) Pair('['.code, mods) else null
                // Explicitly blocked by TouchMobile modality firewall: Ctrl+B (Desktop sidebar), Ctrl+K (Desktop palette)
                KeyEvent.KEYCODE_B, KeyEvent.KEYCODE_K -> null
                else -> null
            }
        }

        if (!hasCmd && !hasAlt) {
            if (keyCode == KeyEvent.KEYCODE_SLASH && hasShift) {
                return Pair('?'.code, UI_MOD_SHIFT)
            }
            if (!hasShift) {
                return when (keyCode) {
                    KeyEvent.KEYCODE_MOVE_HOME -> Pair(UI_KEY_HOME, 0)
                    KeyEvent.KEYCODE_MOVE_END -> Pair(UI_KEY_END, 0)
                    KeyEvent.KEYCODE_F -> Pair('f'.code, 0)
                    KeyEvent.KEYCODE_A -> Pair('a'.code, 0)
                    KeyEvent.KEYCODE_N -> Pair('n'.code, 0)
                    else -> null
                }
            }
        }

        return null
    }

    /**
     * Suppresses OS auto-repeat on discrete action/focus keys when no native text editor is focused,
     * while strictly preserving `DPAD_LEFT`/`DPAD_RIGHT` repeats for rapid move stepping.
     */
    fun shouldSuppressRepeatKey(
        action: Int,
        keyCode: Int,
        repeatCount: Int,
        editorFocused: Boolean,
    ): Boolean {
        if (editorFocused || action != KeyEvent.ACTION_DOWN || repeatCount <= 0) {
            return false
        }
        return when (keyCode) {
            KeyEvent.KEYCODE_SPACE,
            KeyEvent.KEYCODE_ENTER,
            KeyEvent.KEYCODE_NUMPAD_ENTER,
            KeyEvent.KEYCODE_TAB,
            KeyEvent.KEYCODE_ESCAPE,
            -> true
            else -> false
        }
    }

    /**
     * Returns `true` when the pointer event originates from a mouse or stylus rather than a finger touch.
     */
    fun isSecondaryPointerToolOrSource(source: Int, toolType: Int): Boolean {
        return when (toolType) {
            MotionEvent.TOOL_TYPE_MOUSE,
            MotionEvent.TOOL_TYPE_STYLUS,
            MotionEvent.TOOL_TYPE_ERASER,
            -> true
            MotionEvent.TOOL_TYPE_FINGER -> false
            else -> {
                (source and InputDevice.SOURCE_MOUSE) == InputDevice.SOURCE_MOUSE ||
                    (source and InputDevice.SOURCE_MOUSE_RELATIVE) == InputDevice.SOURCE_MOUSE_RELATIVE ||
                    (source and InputDevice.SOURCE_STYLUS) == InputDevice.SOURCE_STYLUS
            }
        }
    }

    /**
     * Determines whether a secondary (`BUTTON_SECONDARY`) pointer event should be intercepted
     * for TouchMobile board annotations. Always bypasses when a native text editor is focused
     * or targeted, or when the event is not from a mouse/stylus source/tool.
     */
    fun shouldInterceptSecondaryPointer(
        source: Int,
        toolType: Int,
        editorFocused: Boolean,
        pointerOverFocusedEditor: Boolean,
    ): Boolean {
        if (editorFocused || pointerOverFocusedEditor) {
            return false
        }
        return isSecondaryPointerToolOrSource(source, toolType)
    }

    fun encodeHwKeyPayload(uiKey: Int, uiMods: Int): ByteArray {
        return ByteBuffer.allocate(8)
            .order(ByteOrder.LITTLE_ENDIAN)
            .putInt(uiKey)
            .putInt(uiMods)
            .array()
    }

    fun encodePointerSecPayload(phase: Int, uiMods: Int, xDp16: Int, yDp16: Int): ByteArray {
        return ByteBuffer.allocate(16)
            .order(ByteOrder.LITTLE_ENDIAN)
            .putInt(phase)
            .putInt(uiMods)
            .putInt(xDp16)
            .putInt(yDp16)
            .array()
    }

    fun pointerModsFromMeta(metaState: Int): Int {
        var m = 0
        if ((metaState and (KeyEvent.META_CTRL_ON or KeyEvent.META_META_ON)) != 0) m = m or UI_MOD_CMD
        if ((metaState and KeyEvent.META_SHIFT_ON) != 0) m = m or UI_MOD_SHIFT
        if ((metaState and KeyEvent.META_ALT_ON) != 0) m = m or UI_MOD_ALT
        return m
    }

    fun shortcutGroupSpecs(): List<ShortcutGroupSpec> {
        val board = ShortcutGroupSpec(
            labelResId = R.string.shortcuts_group_board,
            fallbackLabel = "Board & Navigation",
            items = listOf(
                ShortcutSpec(R.string.shortcut_prev_move, "Previous move", KeyEvent.KEYCODE_DPAD_LEFT, 0),
                ShortcutSpec(R.string.shortcut_next_move, "Next move", KeyEvent.KEYCODE_DPAD_RIGHT, 0),
                ShortcutSpec(R.string.shortcut_start_of_game, "Start of game", KeyEvent.KEYCODE_MOVE_HOME, 0),
                ShortcutSpec(R.string.shortcut_end_of_game, "End of game", KeyEvent.KEYCODE_MOVE_END, 0),
                ShortcutSpec(R.string.shortcut_flip_board, "Flip board", KeyEvent.KEYCODE_F, 0),
                ShortcutSpec(R.string.shortcut_toggle_annotations, "Toggle annotations", KeyEvent.KEYCODE_A, 0),
                ShortcutSpec(R.string.shortcut_move_note, "Move note", KeyEvent.KEYCODE_N, 0),
                ShortcutSpec(R.string.shortcut_sheet_back, "Back in sheet", KeyEvent.KEYCODE_LEFT_BRACKET, KeyEvent.META_CTRL_ON),
            ),
        )
        val analysis = ShortcutGroupSpec(
            labelResId = R.string.shortcuts_group_analysis,
            fallbackLabel = "Analysis & Clipboard",
            items = listOf(
                ShortcutSpec(R.string.shortcut_pause_resume_engine, "Pause / resume engine", KeyEvent.KEYCODE_SPACE, 0),
                ShortcutSpec(R.string.shortcut_run_game_report, "Run Game Report", KeyEvent.KEYCODE_R, KeyEvent.META_CTRL_ON),
                ShortcutSpec(R.string.shortcut_copy_fen, "Copy FEN", KeyEvent.KEYCODE_C, KeyEvent.META_CTRL_ON),
                ShortcutSpec(R.string.shortcut_paste_notation, "Paste PGN / FEN / Lichess URL", KeyEvent.KEYCODE_V, KeyEvent.META_CTRL_ON),
                ShortcutSpec(R.string.shortcut_step_back, "Step back", KeyEvent.KEYCODE_Z, KeyEvent.META_CTRL_ON),
                ShortcutSpec(R.string.shortcut_settings, "Settings", KeyEvent.KEYCODE_COMMA, KeyEvent.META_CTRL_ON),
                ShortcutSpec(R.string.shortcut_keyboard_shortcuts, "Keyboard shortcuts", KeyEvent.KEYCODE_SLASH, KeyEvent.META_SHIFT_ON),
            ),
        )
        return listOf(board, analysis)
    }

    fun buildShortcutGroups(context: Context? = null): List<KeyboardShortcutGroup> {
        return shortcutGroupSpecs().map { group ->
            val groupLabel = context?.getString(group.labelResId) ?: group.fallbackLabel
            val infos = group.items.map { item ->
                val itemLabel = context?.getString(item.labelResId) ?: item.fallbackLabel
                KeyboardShortcutInfo(itemLabel, item.keyCode, item.modifiers)
            }
            KeyboardShortcutGroup(groupLabel, infos)
        }
    }
}
