package io.github.jingyonglee.jchess

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import java.io.File
import java.nio.FloatBuffer
import java.nio.LongBuffer
import java.nio.charset.StandardCharsets

/**
 * Thin `onnxruntime-android` runner for local on-device Maia-2 inference.
 * All 18x8x8 board tensor encoding, Elo bucketing, 1,880-move indexing, legal-move masking,
 * softmax normalization, and value-head conversion live in Blood (`pkg/analysis/src/maia2_math.blood`).
 */
class Maia2InferenceEngine(
    private val modelFile: File,
    private val lowRam: Boolean = false,
) {
    private var env: OrtEnvironment? = null
    private var session: OrtSession? = null

    @Synchronized
    fun ensureLoaded(): Boolean {
        if (session != null) return true
        if (!modelFile.exists() || modelFile.length() == 0L) return false
        return try {
            val e = OrtEnvironment.getEnvironment()
            val opts = OrtSession.SessionOptions().apply {
                setIntraOpNumThreads(if (lowRam) 1 else 2)
                setOptimizationLevel(OrtSession.SessionOptions.OptLevel.ALL_OPT)
            }
            env = e
            session = e.createSession(modelFile.absolutePath, opts)
            true
        } catch (_: Exception) {
            false
        }
    }

    @Synchronized
    fun close() {
        try {
            session?.close()
        } catch (_: Exception) {
        }
        session = null
    }

    @Synchronized
    fun predictPayload(fen: String, eloSelf: Int, eloOppo: Int, legalMovesUci: List<String>): ByteArray? {
        if (!ensureLoaded()) return null
        val e = env ?: return null
        val s = session ?: return null
        if (legalMovesUci.isEmpty()) return null

        val fenBytes = fen.toByteArray(StandardCharsets.UTF_8)
        val boardData = EngineProcessHost.nativeMaia2EncodeBoard(fenBytes) ?: return null
        val eloSelfBin = EngineProcessHost.nativeMaia2EloCategory(eloSelf)
        val eloOppoBin = EngineProcessHost.nativeMaia2EloCategory(eloOppo)

        val boardTensor = OnnxTensor.createTensor(e, FloatBuffer.wrap(boardData), longArrayOf(1, 18, 8, 8))
        val eloSelfTensor = OnnxTensor.createTensor(e, LongBuffer.wrap(longArrayOf(eloSelfBin)), longArrayOf(1))
        val eloOppoTensor = OnnxTensor.createTensor(e, LongBuffer.wrap(longArrayOf(eloOppoBin)), longArrayOf(1))

        return try {
            val requestedOutputs = selectOutputNames(s.outputNames) ?: return null
            val inputs = mapOf(
                "boards" to boardTensor,
                "elo_self" to eloSelfTensor,
                "elo_oppo" to eloOppoTensor,
            )
            s.run(inputs, requestedOutputs).use { result ->
                val logitsRaw = extractFloat1D(result.get("logits_maia").orElse(null)?.value) ?: return null
                if (logitsRaw.size != EXPECTED_LOGITS_LEN) return null
                var hasValue = false
                var valueRaw = 0f
                val vArr = extractFloat1D(result.get("logits_value").orElse(null)?.value)
                val scalar = extractScalarValue(vArr)
                if (scalar != null) {
                    valueRaw = scalar
                    hasValue = true
                }
                val legalCsv = legalMovesUci.joinToString(",").toByteArray(StandardCharsets.UTF_8)
                EngineProcessHost.nativeMaia2DecodeLogits(
                    fenBytes,
                    eloSelf,
                    legalCsv,
                    logitsRaw,
                    valueRaw,
                    hasValue,
                )
            }
        } catch (_: Exception) {
            null
        } finally {
            boardTensor.close()
            eloSelfTensor.close()
            eloOppoTensor.close()
        }
    }

    private fun extractFloat1D(value: Any?): FloatArray? {
        return when (value) {
            is FloatArray -> value
            is Array<*> -> {
                val first = value.firstOrNull()
                if (first is FloatArray) first else null
            }
            else -> null
        }
    }

    companion object {
        const val EXPECTED_LOGITS_LEN = 1880

        internal fun selectOutputNames(available: Set<String>): Set<String>? {
            if ("logits_maia" !in available) return null
            val req = LinkedHashSet<String>(2)
            req.add("logits_maia")
            if ("logits_value" in available) {
                req.add("logits_value")
            }
            return req
        }

        internal fun extractScalarValue(vArr: FloatArray?): Float? {
            return if (vArr != null && vArr.size == 1) vArr[0] else null
        }
    }
}
