package io.github.jingyonglee.jchess

import android.content.Context
import java.io.File
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors

/**
 * Process-scoped holder for long-lived host services shared across MainActivity instances.
 */
class JchessRuntime(appContext: Context, val isLowRam: Boolean = false) {
    val maia2WeightManager: Maia2WeightManager = Maia2WeightManager(File(appContext.filesDir, "weights"))
    val maia2Engine: Maia2InferenceEngine = Maia2InferenceEngine(maia2WeightManager.weightFile(), lowRam = isLowRam)
    val chessComClient: ChessComPubApiClient = ChessComPubApiClient(appContext.cacheDir)
    val maia2Executor: ExecutorService = Executors.newSingleThreadExecutor { r ->
        Thread(r, "jchess-maia2-ort").apply { isDaemon = true }
    }
    @Volatile var activePkce: LichessOAuthHelper.PkceSession? = null
    @Volatile var lichessToken: String? = null
    val mastersCache: LinkedHashMap<String, String> = object : LinkedHashMap<String, String>(64, 0.75f, true) {
        override fun removeEldestEntry(eldest: MutableMap.MutableEntry<String, String>?): Boolean = size > 64
    }
}
