package io.github.jingyonglee.jchess

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import java.io.File
import java.nio.FloatBuffer
import java.nio.LongBuffer
import kotlin.math.exp

/**
 * Local on-device Maia-2 ONNX Runtime inference engine (MIT weights, zero network during inference).
 *
 * Matches CSSLab/maia2 tensor layout:
 * - `boards`: float32 [1, 18, 8, 8] (always from side-to-move perspective; mirrored vertically when Black to move)
 * - `elo_self`: int64 [1] (rating bin 0..10: <1100 -> 0, 1100..1199 -> 1, ..., >=2000 -> 10)
 * - `elo_oppo`: int64 [1]
 * - Outputs: `logits_maia` [1, 1880], optional `logits_value` [1]
 */
class Maia2InferenceEngine(private val modelFile: File) {
    data class MoveProb(val uci: String, val prob: Double)
    data class Prediction(val elo: Int, val winProb: Double, val topMoves: List<MoveProb>)

    private var env: OrtEnvironment? = null
    private var session: OrtSession? = null

    @Synchronized
    fun ensureLoaded(): Boolean {
        if (session != null) return true
        if (!modelFile.exists() || modelFile.length() == 0L) return false
        return try {
            val e = OrtEnvironment.getEnvironment()
            val opts = OrtSession.SessionOptions().apply {
                setIntraOpNumThreads(2)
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
    fun predict(fen: String, eloSelf: Int, eloOppo: Int, legalMovesUci: List<String>): Prediction? {
        if (!ensureLoaded()) return null
        val e = env ?: return null
        val s = session ?: return null
        if (legalMovesUci.isEmpty()) return null

        val parts = fen.trim().split(" ")
        if (parts.size < 4) return null
        val isBlackTurn = parts[1] == "b"

        val boardData = encodeBoard18x8x8(parts[0], isBlackTurn, parts[2], parts[3])
        val eloSelfBin = mapEloToCategory(eloSelf)
        val eloOppoBin = mapEloToCategory(eloOppo)

        val boardTensor = OnnxTensor.createTensor(e, FloatBuffer.wrap(boardData), longArrayOf(1, 18, 8, 8))
        val eloSelfTensor = OnnxTensor.createTensor(e, LongBuffer.wrap(longArrayOf(eloSelfBin)), longArrayOf(1))
        val eloOppoTensor = OnnxTensor.createTensor(e, LongBuffer.wrap(longArrayOf(eloOppoBin)), longArrayOf(1))

        return try {
            val inputs = mapOf(
                "boards" to boardTensor,
                "elo_self" to eloSelfTensor,
                "elo_oppo" to eloOppoTensor,
            )
            s.run(inputs).use { result ->
                val logitsRaw = extractFloat1D(result[0].value) ?: return null
                val winProb = if (result.size() >= 2) {
                    val v = extractFloat1D(result[1].value)?.firstOrNull()?.toDouble() ?: 0.0
                    // Value head is in [-1, 1] or logit; clamp smoothly into [0, 1]
                    val normalized = if (v in -1.0..1.0) (v + 1.0) * 0.5 else 1.0 / (1.0 + exp(-v))
                    normalized.coerceIn(0.0, 1.0)
                } else {
                    0.5
                }

                // Mask logits to legal moves (mirroring into white-to-move frame if Black)
                val scored = ArrayList<Pair<String, Double>>(legalMovesUci.size)
                var maxLogit = Double.NEGATIVE_INFINITY
                for (uci in legalMovesUci) {
                    val canonical = if (isBlackTurn) mirrorMove(uci) else uci
                    val idx = MOVE_TO_INDEX[canonical] ?: continue
                    if (idx < logitsRaw.size) {
                        val l = logitsRaw[idx].toDouble()
                        if (l > maxLogit) maxLogit = l
                        scored.add(uci to l)
                    }
                }
                if (scored.isEmpty()) return null

                var sumExp = 0.0
                val exps = DoubleArray(scored.size)
                for (i in scored.indices) {
                    val ex = exp(scored[i].second - maxLogit)
                    exps[i] = ex
                    sumExp += ex
                }
                val probs = scored.indices.map { i ->
                    MoveProb(scored[i].first, if (sumExp > 0.0) exps[i] / sumExp else 0.0)
                }.sortedByDescending { it.prob }.take(5)

                Prediction(elo = eloSelf, winProb = winProb, topMoves = probs)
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

    private fun mapEloToCategory(elo: Int): Long {
        if (elo < 1100) return 0L
        if (elo >= 2000) return 10L
        return ((elo - 1100) / 100 + 1).toLong()
    }

    /**
     * Exact CSSLab/maia2 18x8x8 tensor encoding:
     * Channels 0..5: White P, N, B, R, Q, K (or side-to-move after vertical mirror when Black)
     * Channels 6..11: Black P, N, B, R, Q, K
     * Channel 12: Turn (always 1.0 after mirroring to White-to-move)
     * Channels 13..16: Castling WK, WQ, BK, BQ (swapped when mirrored)
     * Channel 17: En passant target square
     */
    private fun encodeBoard18x8x8(
        placement: String,
        mirrorForBlack: Boolean,
        castling: String,
        ep: String,
    ): FloatArray {
        val out = FloatArray(18 * 8 * 8)
        val ranks = placement.split("/")
        if (ranks.size == 8) {
            for (fenRankIdx in 0 until 8) {
                val rank = 7 - fenRankIdx // 0 = rank 1, 7 = rank 8
                var file = 0
                for (ch in ranks[fenRankIdx]) {
                    if (ch in '1'..'8') {
                        file += (ch - '0')
                    } else if (file < 8) {
                        val isWhitePiece = ch.isUpperCase()
                        val typeIdx = when (ch.lowercaseChar()) {
                            'p' -> 0
                            'n' -> 1
                            'b' -> 2
                            'r' -> 3
                            'q' -> 4
                            'k' -> 5
                            else -> -1
                        }
                        if (typeIdx >= 0) {
                            val effectiveWhite = if (mirrorForBlack) !isWhitePiece else isWhitePiece
                            val effectiveRank = if (mirrorForBlack) 7 - rank else rank
                            val channel = typeIdx + if (effectiveWhite) 0 else 6
                            out[channel * 64 + effectiveRank * 8 + file] = 1.0f
                        }
                        file++
                    }
                }
            }
        }

        // Channel 12: turn (always 1.0 because Black positions are mirrored to White-to-move)
        for (sq in 0 until 64) {
            out[12 * 64 + sq] = 1.0f
        }

        // Channels 13..16: castling rights
        val wk = castling.contains('K')
        val wq = castling.contains('Q')
        val bk = castling.contains('k')
        val bq = castling.contains('q')
        val rights = if (mirrorForBlack) booleanArrayOf(bk, bq, wk, wq) else booleanArrayOf(wk, wq, bk, bq)
        for (i in 0 until 4) {
            if (rights[i]) {
                val base = (13 + i) * 64
                for (sq in 0 until 64) out[base + sq] = 1.0f
            }
        }

        // Channel 17: en passant square
        if (ep.length == 2 && ep[0] in 'a'..'h' && ep[1] in '1'..'8') {
            val ef = ep[0] - 'a'
            val er = ep[1] - '1'
            val effectiveRank = if (mirrorForBlack) 7 - er else er
            out[17 * 64 + effectiveRank * 8 + ef] = 1.0f
        }
        return out
    }

    companion object {
        private fun mirrorSquare(sq: String): String {
            val file = sq[0]
            val rank = '9' - (sq[1] - '0')
            return "$file$rank"
        }

        fun mirrorMove(uci: String): String {
            if (uci.length < 4) return uci
            val from = mirrorSquare(uci.substring(0, 2))
            val to = mirrorSquare(uci.substring(2, 4))
            val promo = if (uci.length > 4) uci.substring(4) else ""
            return "$from$to$promo"
        }

        /**
         * Generates the exact 1,880-move Maia-2 canonical move dictionary matching
         * `python-chess` (`scan_reversed` bitboard iteration order for Queen + Knight moves
         * from each square 0..63, followed by white 7th-rank pawn promotions).
         */
        val MOVE_TO_INDEX: Map<String, Int> by lazy {
            val moves = ArrayList<String>(1880)
            fun sqName(sq: Int): String = "${'a' + (sq % 8)}${'1' + (sq / 8)}"

            for (rank in 0 until 8) {
                for (file in 0 until 8) {
                    val fromSq = rank * 8 + file
                    val fromStr = sqName(fromSq)

                    // Queen attacks bitboard, iterated high-to-low (python-chess scan_reversed)
                    var qMask = 0L
                    val dirs = arrayOf(
                        intArrayOf(1, 0), intArrayOf(-1, 0), intArrayOf(0, 1), intArrayOf(0, -1),
                        intArrayOf(1, 1), intArrayOf(1, -1), intArrayOf(-1, 1), intArrayOf(-1, -1),
                    )
                    for (d in dirs) {
                        var nf = file + d[0]
                        var nr = rank + d[1]
                        while (nf in 0..7 && nr in 0..7) {
                            qMask = qMask or (1L shl (nr * 8 + nf))
                            nf += d[0]
                            nr += d[1]
                        }
                    }
                    for (toSq in 63 downTo 0) {
                        if (((qMask ushr toSq) and 1L) != 0L) {
                            moves.add("$fromStr${sqName(toSq)}")
                        }
                    }

                    // Knight attacks bitboard, iterated high-to-low
                    var nMask = 0L
                    val jumps = arrayOf(
                        intArrayOf(1, 2), intArrayOf(2, 1), intArrayOf(2, -1), intArrayOf(1, -2),
                        intArrayOf(-1, -2), intArrayOf(-2, -1), intArrayOf(-2, 1), intArrayOf(-1, 2),
                    )
                    for (j in jumps) {
                        val nf = file + j[0]
                        val nr = rank + j[1]
                        if (nf in 0..7 && nr in 0..7) {
                            nMask = nMask or (1L shl (nr * 8 + nf))
                        }
                    }
                    for (toSq in 63 downTo 0) {
                        if (((nMask ushr toSq) and 1L) != 0L) {
                            moves.add("$fromStr${sqName(toSq)}")
                        }
                    }
                }
            }

            // Pawn promotions (White 7th -> 8th rank, exact CSSLab/maia2 order)
            val promos = arrayOf("q", "r", "b", "n")
            for (f in 0 until 8) {
                val fc = 'a' + f
                for (p in promos) moves.add("${fc}7${fc}8$p")
                if (f > 0) {
                    val lc = 'a' + (f - 1)
                    for (p in promos) moves.add("${fc}7${lc}8$p")
                }
                if (f < 7) {
                    val rc = 'a' + (f + 1)
                    for (p in promos) moves.add("${fc}7${rc}8$p")
                }
            }

            val map = HashMap<String, Int>(moves.size * 2)
            for (i in moves.indices) {
                map[moves[i]] = i
            }
            map
        }
    }
}
