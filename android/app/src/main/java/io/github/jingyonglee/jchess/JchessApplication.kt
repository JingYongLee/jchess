package io.github.jingyonglee.jchess

import android.app.Application

/**
 * Process-scoped Android Application hosting long-lived JChess runtime services
 * so foldable posture changes, multi-window resizes, and rare Activity recreations
 * never tear down active engines, Maia-2 weights, or PKCE/cache state.
 */
class JchessApplication : Application() {
    lateinit var runtime: JchessRuntime
        private set

    override fun onCreate() {
        super.onCreate()
        runtime = JchessRuntime(this)
    }
}
