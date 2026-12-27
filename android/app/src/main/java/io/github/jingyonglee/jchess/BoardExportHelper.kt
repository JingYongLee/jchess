package io.github.jingyonglee.jchess

import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Typeface
import androidx.core.content.FileProvider
import java.io.BufferedOutputStream
import java.io.File
import java.io.FileOutputStream

/**
 * Renders crisp high-resolution board PNGs and animated GIF89a replays from FEN lists
 * matching the user's active jchess board theme and orientation, sharing via FileProvider.
 */
object BoardExportHelper {
    private fun themeColors(themeId: String): Pair<Int, Int> = when (themeId) {
        "blood_dark", "blood_light" -> 0xE6E7EB to 0x636B78
        "slate_blue" -> 0xE6ECF2 to 0x6B849B
        "walnut" -> 0xEFE6D8 to 0xA67C58
        "radiant_indigo" -> 0xE4E6FA to 0x6B68DE
        else -> 0xEAE6D7 to 0x6A994F
    }

    private fun pieceGlyph(ch: Char): String = when (ch) {
        'K' -> "\u2654"
        'Q' -> "\u2655"
        'R' -> "\u2656"
        'B' -> "\u2657"
        'N' -> "\u2658"
        'P' -> "\u2659"
        'k' -> "\u265A"
        'q' -> "\u265B"
        'r' -> "\u265C"
        'b' -> "\u265D"
        'n' -> "\u265E"
        'p' -> "\u265F"
        else -> ""
    }

    fun renderBoardBitmap(
        fen: String,
        sizePx: Int,
        themeId: String,
        flipped: Boolean,
    ): Bitmap {
        val (lightRgb, darkRgb) = themeColors(themeId)
        val bmp = Bitmap.createBitmap(sizePx, sizePx, Bitmap.Config.ARGB_8888)
        val canvas = Canvas(bmp)
        val sq = sizePx / 8f
        val sqPaint = Paint(Paint.ANTI_ALIAS_FLAG)
        val coordPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            textSize = sq * 0.17f
            typeface = Typeface.DEFAULT_BOLD
        }
        val fillPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            textSize = sq * 0.78f
            textAlign = Paint.Align.CENTER
        }
        val strokePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            textSize = sq * 0.78f
            textAlign = Paint.Align.CENTER
            style = Paint.Style.STROKE
            strokeWidth = sq * 0.045f
            strokeJoin = Paint.Join.ROUND
        }

        val placement = fen.trim().split(" ").firstOrNull().orEmpty()
        val board = CharArray(64) { ' ' }
        var rank = 7
        var file = 0
        for (ch in placement) {
            when {
                ch == '/' -> {
                    rank--
                    file = 0
                }
                ch in '1'..'8' -> file += (ch - '0')
                else -> {
                    if (rank in 0..7 && file in 0..7) {
                        board[rank * 8 + file] = ch
                    }
                    file++
                }
            }
        }

        val fm = fillPaint.fontMetrics
        val textOffsetY = (sq - (fm.ascent + fm.descent)) * 0.5f

        for (r in 0..7) {
            for (c in 0..7) {
                val bFile = if (flipped) 7 - c else c
                val bRank = if (flipped) r else 7 - r
                val isLight = (bFile + bRank) % 2 == 1
                sqPaint.color = (0xFF shl 24) or (if (isLight) lightRgb else darkRgb)
                val x0 = c * sq
                val y0 = r * sq
                canvas.drawRect(x0, y0, x0 + sq, y0 + sq, sqPaint)

                if (c == 0) {
                    coordPaint.color = (0xD0 shl 24) or (if (isLight) darkRgb else lightRgb)
                    canvas.drawText("${bRank + 1}", x0 + sq * 0.06f, y0 + sq * 0.21f, coordPaint)
                }
                if (r == 7) {
                    coordPaint.color = (0xD0 shl 24) or (if (isLight) darkRgb else lightRgb)
                    canvas.drawText("${'a' + bFile}", x0 + sq * 0.80f, y0 + sq * 0.93f, coordPaint)
                }

                val pc = board[bRank * 8 + bFile]
                if (pc != ' ') {
                    val isWhite = pc.isUpperCase()
                    val glyph = pieceGlyph(pc.lowercaseChar())
                    strokePaint.color = if (isWhite) Color.rgb(24, 24, 28) else Color.rgb(245, 245, 248)
                    fillPaint.color = if (isWhite) Color.rgb(250, 250, 252) else Color.rgb(24, 26, 30)
                    canvas.drawText(glyph, x0 + sq * 0.5f, y0 + textOffsetY, strokePaint)
                    canvas.drawText(glyph, x0 + sq * 0.5f, y0 + textOffsetY, fillPaint)
                }
            }
        }
        return bmp
    }

    fun exportAndSharePng(
        context: Context,
        fen: String,
        themeId: String,
        flipped: Boolean,
    ): File {
        val dir = File(context.cacheDir, "exports").apply { mkdirs() }
        val outFile = File(dir, "jchess_position.png")
        val bmp = renderBoardBitmap(fen, 768, themeId, flipped)
        try {
            FileOutputStream(outFile).use { fos ->
                bmp.compress(Bitmap.CompressFormat.PNG, 100, fos)
            }
        } finally {
            bmp.recycle()
        }
        return outFile
    }

    fun exportAndShareGif(
        context: Context,
        fens: List<String>,
        themeId: String,
        flipped: Boolean,
    ): File {
        val dir = File(context.cacheDir, "exports").apply { mkdirs() }
        val outFile = File(dir, "jchess_game.gif")
        val (lightRgb, darkRgb) = themeColors(themeId)
        val sizePx = 480
        BufferedOutputStream(FileOutputStream(outFile)).use { bos ->
            val writer = BoardGifWriter(bos, sizePx, sizePx, lightRgb, darkRgb)
            for (idx in fens.indices) {
                val bmp = renderBoardBitmap(fens[idx], sizePx, themeId, flipped)
                try {
                    val delayCs = if (idx == fens.lastIndex) 180 else 80
                    writer.frame(bmp, delayCs)
                } finally {
                    bmp.recycle()
                }
            }
            writer.finish()
        }
        return outFile
    }

    fun launchShareIntent(context: Context, file: File, mimeType: String, title: String) {
        val uri = FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", file)
        val intent = Intent(Intent.ACTION_SEND).apply {
            type = mimeType
            putExtra(Intent.EXTRA_STREAM, uri)
            putExtra(Intent.EXTRA_SUBJECT, title)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
        context.startActivity(Intent.createChooser(intent, title))
    }
}
