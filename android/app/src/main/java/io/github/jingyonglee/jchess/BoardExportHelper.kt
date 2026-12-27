package io.github.jingyonglee.jchess

import android.content.Context
import android.content.Intent
import androidx.core.content.FileProvider
import java.io.File
import java.nio.charset.StandardCharsets

/**
 * Thin Android OS adapter for PNG/GIF export.
 * All SVG board rasterization, PNG encoding, and GIF89a LZW encoding live in Blood (`pkg/vrt_render`).
 */
object BoardExportHelper {
    fun exportPng(
        context: Context,
        fen: String,
        themeId: String,
        pieceTheme: String,
        flipped: Boolean,
        assetsDir: String,
    ): File? {
        val dir = File(context.cacheDir, "exports").apply { mkdirs() }
        val outFile = File(dir, "jchess_position.png")
        val ok = EngineProcessHost.nativeExportPng(
            fen.toByteArray(StandardCharsets.UTF_8),
            themeId.toByteArray(StandardCharsets.UTF_8),
            pieceTheme.toByteArray(StandardCharsets.UTF_8),
            flipped,
            assetsDir.toByteArray(StandardCharsets.UTF_8),
            outFile.absolutePath.toByteArray(StandardCharsets.UTF_8),
        )
        return if (ok && outFile.exists()) outFile else null
    }

    fun exportGif(
        context: Context,
        fensCsv: String,
        themeId: String,
        pieceTheme: String,
        flipped: Boolean,
        assetsDir: String,
    ): File? {
        val dir = File(context.cacheDir, "exports").apply { mkdirs() }
        val outFile = File(dir, "jchess_game.gif")
        val ok = EngineProcessHost.nativeExportGif(
            fensCsv.toByteArray(StandardCharsets.UTF_8),
            themeId.toByteArray(StandardCharsets.UTF_8),
            pieceTheme.toByteArray(StandardCharsets.UTF_8),
            flipped,
            assetsDir.toByteArray(StandardCharsets.UTF_8),
            outFile.absolutePath.toByteArray(StandardCharsets.UTF_8),
        )
        return if (ok && outFile.exists()) outFile else null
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
