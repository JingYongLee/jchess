package io.github.jingyonglee.jchess

import android.content.Context
import android.media.AudioAttributes
import android.media.SoundPool
import android.util.Log
import java.io.File
import java.io.FileOutputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.math.PI
import kotlin.math.exp
import kotlin.math.sin

/**
 * Low-latency lifecycle-bound chess SFX engine backed by Android `SoundPool`.
 * Preloads procedurally synthesized 48 kHz mono PCM16 WAV clips into `cacheDir/sfx/`
 * so playback is instant, polyphonic, and reliable on Pixel Tensor / Android 14+ mixers.
 */
object SoundPlayer {
    private const val TAG = "jchess_sfx"
    private const val SAMPLE_RATE = 48000

    private var pool: SoundPool? = null
    private val soundIds = ConcurrentHashMap<String, Int>()
    private val loadedIds = ConcurrentHashMap.newKeySet<Int>()
    private val initialized = AtomicBoolean(false)

    @Synchronized
    fun init(context: Context) {
        if (initialized.getAndSet(true)) return
        val attrs = AudioAttributes.Builder()
            .setUsage(AudioAttributes.USAGE_GAME)
            .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
            .build()
        val sp = SoundPool.Builder()
            .setMaxStreams(4)
            .setAudioAttributes(attrs)
            .build()
        sp.setOnLoadCompleteListener { _, sampleId, status ->
            if (status == 0) {
                loadedIds.add(sampleId)
            } else {
                Log.w(TAG, "SoundPool load failed for sampleId=$sampleId status=$status")
            }
        }
        pool = sp

        val sfxDir = File(context.cacheDir, "sfx").apply { mkdirs() }
        val clips = mapOf(
            "move" to synthWoodClick(durationMs = 34, freqHz = 310.0, decay = 95.0, amp = 0.62),
            "capture" to synthWoodClick(durationMs = 52, freqHz = 195.0, decay = 65.0, amp = 0.78),
            "check" to synthTone(durationMs = 85, freqHz = 880.0, decay = 30.0, amp = 0.55),
            "castle" to synthDoubleTap(),
            "low_time" to synthTone(durationMs = 70, freqHz = 1046.5, decay = 36.0, amp = 0.52),
            "flag_fall" to synthFlagFall(),
        )
        for ((name, pcm) in clips) {
            try {
                val wavFile = File(sfxDir, "$name.wav")
                writeWavPcm16Mono(wavFile, pcm)
                val id = sp.load(wavFile.absolutePath, 1)
                if (id != 0) {
                    soundIds[name] = id
                } else {
                    Log.w(TAG, "SoundPool.load returned 0 for $name")
                }
            } catch (e: Exception) {
                Log.w(TAG, "Failed to prepare SFX clip '$name'", e)
            }
        }
    }

    fun play(kind: String) {
        val sp = pool ?: run {
            Log.w(TAG, "play($kind) skipped: SoundPool not initialized")
            return
        }
        val key = if (soundIds.containsKey(kind)) kind else "move"
        val id = soundIds[key] ?: return
        if (!loadedIds.contains(id)) {
            Log.w(TAG, "play($key) skipped: sampleId=$id not yet loaded")
            return
        }
        val stream = sp.play(id, 1.0f, 1.0f, 1, 0, 1.0f)
        if (stream == 0) {
            Log.w(TAG, "SoundPool.play returned 0 for '$key' (sampleId=$id)")
        }
    }

    @Synchronized
    fun release() {
        try {
            pool?.release()
        } catch (e: Exception) {
            Log.w(TAG, "Error releasing SoundPool", e)
        }
        pool = null
        soundIds.clear()
        loadedIds.clear()
        initialized.set(false)
    }

    private fun synthWoodClick(durationMs: Int, freqHz: Double, decay: Double, amp: Double): ShortArray {
        val n = (SAMPLE_RATE * durationMs) / 1000
        val out = ShortArray(n)
        for (i in 0 until n) {
            val t = i.toDouble() / SAMPLE_RATE
            val attack = (i / (SAMPLE_RATE * 0.0015)).coerceAtMost(1.0)
            val env = attack * exp(-decay * t)
            val wave = sin(2.0 * PI * freqHz * t) * 0.65 +
                sin(2.0 * PI * freqHz * 2.18 * t) * 0.25 +
                sin(2.0 * PI * freqHz * 3.7 * t) * 0.10
            out[i] = (wave * env * amp * Short.MAX_VALUE).toInt().coerceIn(-32767, 32767).toShort()
        }
        return out
    }

    private fun synthTone(durationMs: Int, freqHz: Double, decay: Double, amp: Double): ShortArray {
        val n = (SAMPLE_RATE * durationMs) / 1000
        val out = ShortArray(n)
        for (i in 0 until n) {
            val t = i.toDouble() / SAMPLE_RATE
            val attack = (i / (SAMPLE_RATE * 0.002)).coerceAtMost(1.0)
            val env = attack * exp(-decay * t)
            val wave = sin(2.0 * PI * freqHz * t) * 0.8 + sin(2.0 * PI * freqHz * 1.5 * t) * 0.2
            out[i] = (wave * env * amp * Short.MAX_VALUE).toInt().coerceIn(-32767, 32767).toShort()
        }
        return out
    }

    private fun synthDoubleTap(): ShortArray {
        val a = synthWoodClick(28, 290.0, 105.0, 0.56)
        val gap = ShortArray((SAMPLE_RATE * 38) / 1000)
        val b = synthWoodClick(34, 350.0, 95.0, 0.64)
        return a + gap + b
    }

    private fun synthFlagFall(): ShortArray {
        val a = synthTone(90, 523.25, 24.0, 0.58)
        val gap = ShortArray((SAMPLE_RATE * 30) / 1000)
        val b = synthTone(160, 392.0, 16.0, 0.62)
        return a + gap + b
    }

    private fun writeWavPcm16Mono(file: File, pcm: ShortArray) {
        val dataBytes = pcm.size * 2
        val header = ByteBuffer.allocate(44).order(ByteOrder.LITTLE_ENDIAN).apply {
            put("RIFF".toByteArray(Charsets.US_ASCII))
            putInt(36 + dataBytes)
            put("WAVE".toByteArray(Charsets.US_ASCII))
            put("fmt ".toByteArray(Charsets.US_ASCII))
            putInt(16) // PCM fmt chunk size
            putShort(1) // AudioFormat = PCM
            putShort(1) // NumChannels = 1 (mono)
            putInt(SAMPLE_RATE)
            putInt(SAMPLE_RATE * 2) // ByteRate
            putShort(2) // BlockAlign
            putShort(16) // BitsPerSample
            put("data".toByteArray(Charsets.US_ASCII))
            putInt(dataBytes)
        }.array()
        val body = ByteBuffer.allocate(dataBytes).order(ByteOrder.LITTLE_ENDIAN)
        for (s in pcm) body.putShort(s)
        FileOutputStream(file).use { fos ->
            fos.write(header)
            fos.write(body.array())
        }
    }
}
