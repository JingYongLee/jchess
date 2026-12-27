package io.github.jingyonglee.jchess

import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import kotlin.math.PI
import kotlin.math.exp
import kotlin.math.sin

/**
 * Zero-asset procedural chess sound synthesizer (quiet wood click, capture thud, check ping, castle double-tap).
 * Runs on a background daemon thread so audio never blocks Choreographer or Vulkan.
 */
object SoundPlayer {
    private const val SAMPLE_RATE = 22050

    fun play(kind: String) {
        Thread({
            try {
                val pcm = when (kind) {
                    "capture" -> synthWoodClick(durationMs = 42, freqHz = 210.0, decay = 75.0, amp = 0.55)
                    "check" -> synthTone(durationMs = 65, freqHz = 880.0, decay = 38.0, amp = 0.38)
                    "castle" -> synthDoubleTap()
                    else -> synthWoodClick(durationMs = 28, freqHz = 320.0, decay = 110.0, amp = 0.42)
                }
                playPcm(pcm)
            } catch (_: Exception) {
            }
        }, "jchess-sfx").apply {
            isDaemon = true
            start()
        }
    }

    private fun synthWoodClick(durationMs: Int, freqHz: Double, decay: Double, amp: Double): ShortArray {
        val n = (SAMPLE_RATE * durationMs) / 1000
        val out = ShortArray(n)
        for (i in 0 until n) {
            val t = i.toDouble() / SAMPLE_RATE
            val env = exp(-decay * t)
            val wave = sin(2.0 * PI * freqHz * t) * 0.7 + sin(2.0 * PI * freqHz * 2.3 * t) * 0.3
            out[i] = (wave * env * amp * Short.MAX_VALUE).toInt().coerceIn(-32767, 32767).toShort()
        }
        return out
    }

    private fun synthTone(durationMs: Int, freqHz: Double, decay: Double, amp: Double): ShortArray {
        val n = (SAMPLE_RATE * durationMs) / 1000
        val out = ShortArray(n)
        for (i in 0 until n) {
            val t = i.toDouble() / SAMPLE_RATE
            val env = exp(-decay * t)
            val wave = sin(2.0 * PI * freqHz * t)
            out[i] = (wave * env * amp * Short.MAX_VALUE).toInt().coerceIn(-32767, 32767).toShort()
        }
        return out
    }

    private fun synthDoubleTap(): ShortArray {
        val a = synthWoodClick(24, 300.0, 115.0, 0.38)
        val gap = ShortArray((SAMPLE_RATE * 32) / 1000)
        val b = synthWoodClick(28, 360.0, 105.0, 0.42)
        return a + gap + b
    }

    private fun playPcm(pcm: ShortArray) {
        val minBuf = AudioTrack.getMinBufferSize(
            SAMPLE_RATE,
            AudioFormat.CHANNEL_OUT_MONO,
            AudioFormat.ENCODING_PCM_16BIT,
        )
        val bufBytes = maxOf(minBuf, pcm.size * 2)
        val track = AudioTrack.Builder()
            .setAudioAttributes(
                AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_GAME)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                    .build(),
            )
            .setAudioFormat(
                AudioFormat.Builder()
                    .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                    .setSampleRate(SAMPLE_RATE)
                    .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                    .build(),
            )
            .setBufferSizeInBytes(bufBytes)
            .setTransferMode(AudioTrack.MODE_STATIC)
            .build()
        try {
            track.write(pcm, 0, pcm.size)
            track.play()
            Thread.sleep((pcm.size * 1000L / SAMPLE_RATE) + 25L)
        } finally {
            try {
                track.stop()
            } catch (_: Exception) {
            }
            track.release()
        }
    }
}
