package io.github.jingyonglee.jchess

import android.graphics.Bitmap
import java.io.OutputStream

/**
 * Pure-Kotlin GIF89a LZW encoder (zero external deps), adapted from DroidChess.
 * Embeds the active board theme's exact light/dark square RGB colors into the 256-color palette.
 */
internal class BoardGifWriter(
    private val output: OutputStream,
    private val width: Int,
    private val height: Int,
    lightRgb: Int = 0xEAE6D7,
    darkRgb: Int = 0x6A994F,
) {
    private val palette =
        IntArray(256) { index ->
            when {
                index < 216 ->
                    ((index / 36 * 51) shl 16) or ((index / 6 % 6 * 51) shl 8) or (index % 6 * 51)
                index < 248 -> ((index - 216) * 255 / 31).let { (it shl 16) or (it shl 8) or it }
                else ->
                    intArrayOf(
                        lightRgb and 0xffffff,
                        darkRgb and 0xffffff,
                        0xF6F6EF,
                        0x1C1F26,
                        0xCFD2C8,
                        0x111315,
                        0x10B981,
                        0xEF4444,
                    )[index - 248]
            }
        }
    private val exact = palette.withIndex().associate { (index, color) -> color to index }
    private val lookup = IntArray(32768) { -1 }
    private val pixels = IntArray(width * height)

    init {
        require(width in 1..65535 && height in 1..65535)
        output.write("GIF89a".toByteArray(Charsets.US_ASCII))
        word(width)
        word(height)
        output.write(byteArrayOf(0xf7.toByte(), 0, 0))
        for (color in palette) {
            output.write(
                byteArrayOf((color shr 16).toByte(), (color shr 8).toByte(), color.toByte()),
            )
        }
        output.write(byteArrayOf(0x21, 0xff.toByte(), 11))
        output.write("NETSCAPE2.0".toByteArray(Charsets.US_ASCII))
        output.write(byteArrayOf(3, 1, 0, 0, 0))
    }

    fun frame(bitmap: Bitmap, delayCentiseconds: Int) {
        require(bitmap.width == width && bitmap.height == height)
        output.write(byteArrayOf(0x21, 0xf9.toByte(), 4, 4))
        word(delayCentiseconds)
        output.write(byteArrayOf(0, 0, 0x2c))
        word(0)
        word(0)
        word(width)
        word(height)
        output.write(0)
        output.write(8)
        bitmap.getPixels(pixels, 0, width, 0, 0, width, height)
        val codes = GifCodes(output)
        val dictionary = HashMap<Int, Int>(4096)
        var next = 258
        var bits = 9
        fun emit(code: Int) {
            codes.write(code, bits)
            if (next == 1 shl bits && bits < 12) bits++
        }
        emit(256)
        var prefix = colorIndex(pixels[0])
        for (index in 1 until pixels.size) {
            val color = colorIndex(pixels[index])
            val key = (prefix shl 8) or color
            val existing = dictionary[key]
            if (existing != null) {
                prefix = existing
            } else {
                emit(prefix)
                if (next < 4096) {
                    dictionary[key] = next++
                } else {
                    emit(256)
                    dictionary.clear()
                    next = 258
                    bits = 9
                }
                prefix = color
            }
        }
        emit(prefix)
        emit(257)
        codes.finish()
    }

    fun finish() = output.write(0x3b)

    private fun word(value: Int) {
        output.write(value and 255)
        output.write(value shr 8 and 255)
    }

    private fun colorIndex(argb: Int): Int {
        val rgb = argb and 0xffffff
        exact[rgb]?.let { return it }
        val key = ((rgb shr 9) and 0x7c00) or ((rgb shr 6) and 0x3e0) or ((rgb shr 3) and 31)
        if (lookup[key] >= 0) return lookup[key]
        val red = ((key shr 10) * 8) + 4
        val green = ((key shr 5 and 31) * 8) + 4
        val blue = (key and 31) * 8 + 4
        val nearest =
            palette.indices.minBy { index ->
                val color = palette[index]
                val dr = red - (color shr 16)
                val dg = green - (color shr 8 and 255)
                val db = blue - (color and 255)
                dr * dr + dg * dg + db * db
            }
        lookup[key] = nearest
        return nearest
    }
}

private class GifCodes(private val output: OutputStream) {
    private val block = ByteArray(255)
    private var length = 0
    private var pending = 0
    private var count = 0

    fun write(code: Int, bits: Int) {
        pending = pending or (code shl count)
        count += bits
        while (count >= 8) {
            byte(pending and 255)
            pending = pending ushr 8
            count -= 8
        }
    }

    fun finish() {
        if (count > 0) byte(pending and 255)
        flush()
        output.write(0)
    }

    private fun byte(value: Int) {
        block[length++] = value.toByte()
        if (length == block.size) flush()
    }

    private fun flush() {
        if (length > 0) {
            output.write(length)
            output.write(block, 0, length)
            length = 0
        }
    }
}
