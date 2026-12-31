package io.github.jingyonglee.jchess

import android.app.ActivityManager
import android.app.Application
import android.content.ComponentCallbacks2
import android.content.Context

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
        val am = getSystemService(Context.ACTIVITY_SERVICE) as? ActivityManager
        runtime = JchessRuntime(this, isLowRam = am?.isLowRamDevice == true)
    }

    @Suppress("DEPRECATION")
    override fun onTrimMemory(level: Int) {
        super.onTrimMemory(level)
        if (!::runtime.isInitialized) return
        val shouldRelease = level >= ComponentCallbacks2.TRIM_MEMORY_RUNNING_LOW ||
            (runtime.isLowRam && level >= ComponentCallbacks2.TRIM_MEMORY_UI_HIDDEN)
        if (shouldRelease) {
            runtime.maia2Engine.close()
        }
    }

    override fun onLowMemory() {
        super.onLowMemory()
        if (::runtime.isInitialized) {
            runtime.maia2Engine.close()
        }
    }
}
