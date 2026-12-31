package io.github.jingyonglee.jchess

import android.content.Context
import io.sentry.Sentry
import io.sentry.SentryEvent
import io.sentry.SentryLevel
import io.sentry.android.core.SentryAndroid
import io.sentry.protocol.Message
import java.io.File
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Privacy-first, strictly opt-in Android Sentry controller.
 *
 * Enforces:
 * - Zero auto-init (manifest providers stripped).
 * - Immediate capture/transmission gate closure + isolated cache purge on revocation.
 * - Pre-consent ANR / historical ApplicationExitInfo / auto-sessions / auto-breadcrumbs / user ID disabled.
 * - Strictly allowlisted structured diagnostic events (zero FEN, PGN, handles, paths, or tokens).
 */
object SentryController {
    private const val CACHE_DIR_NAME = "sentry_jchess"

    internal val ALLOWED_FAULTS = setOf(
        "storage_save_failed",
        "engine_transport_fault",
        "engine_start_failed",
        "maia2_load_failed",
        "ble_protocol_error",
        "manual_test_event",
    )

    internal val ALLOWED_ENGINES = setOf(
        "",
        "stockfish",
        "patricia",
        "berserk",
        "plentychess",
        "lc0",
        "maia2",
    )

    internal val consentActive = AtomicBoolean(false)

    internal fun isValidHttpsDsn(dsn: String): Boolean {
        val t = dsn.trim()
        return t.startsWith("https://") && t.contains("@") && t.length <= 512
    }

    internal fun purgeCacheDir(cacheRoot: File): Boolean {
        val dir = File(cacheRoot, CACHE_DIR_NAME)
        return if (dir.exists()) dir.deleteRecursively() else true
    }

    internal fun sanitizeEventForPrivacy(event: SentryEvent): SentryEvent? {
        if (!consentActive.get()) {
            return null
        }
        // Strip persistent installation/user identity; server-side IP scrubbing is also enabled.
        event.user = null
        event.setTag("platform", "android")
        event.setTag("build_type", if (BuildConfig.DEBUG) "debug" else "release")
        return event
    }

    /**
     * Applies authoritative opt-in/opt-out consent from Blood `BoardApp`.
     * Returns `true` only when Sentry is actively initialized with a valid HTTPS DSN.
     */
    @Synchronized
    fun setConsent(context: Context, enabled: Boolean, dsnOverride: String? = null): Boolean {
        val cacheRoot = context.cacheDir
        if (!enabled) {
            // Close gate FIRST so any in-flight flush during close() is dropped by beforeSend.
            consentActive.set(false)
            runCatching {
                if (Sentry.isEnabled()) {
                    Sentry.close()
                }
            }
            purgeCacheDir(cacheRoot)
            return false
        }

        val dsn = (dsnOverride ?: BuildConfig.SENTRY_DSN).trim()
        if (!isValidHttpsDsn(dsn)) {
            consentActive.set(false)
            return false
        }

        // Start from a clean cache dir so no pre-consent or pre-revocation artifacts can be flushed.
        val isolatedCache = File(cacheRoot, CACHE_DIR_NAME)
        if (!isolatedCache.exists()) {
            isolatedCache.mkdirs()
        }

        consentActive.set(true)
        if (!Sentry.isEnabled()) {
            SentryAndroid.init(context.applicationContext) { options ->
                options.dsn = dsn
                options.release = "jchess@${BuildConfig.VERSION_NAME}"
                options.environment = if (BuildConfig.DEBUG) "debug" else "release"
                options.cacheDirPath = isolatedCache.absolutePath
                options.isAnrEnabled = false
                options.isEnableAutoSessionTracking = false
                options.isEnableActivityLifecycleBreadcrumbs = false
                options.isEnableAppLifecycleBreadcrumbs = false
                options.isEnableSystemEventBreadcrumbs = false
                options.isEnableAppComponentBreadcrumbs = false
                options.isEnableUserInteractionBreadcrumbs = false
                options.isEnableNetworkEventBreadcrumbs = false
                options.isSendClientReports = false
                options.tracesSampleRate = 0.0
                options.isAttachStacktrace = true
                options.setBeforeSend { event, _ -> sanitizeEventForPrivacy(event) }
            }
        }
        return Sentry.isEnabled() && consentActive.get()
    }

    /**
     * Captures a strictly allowlisted structured diagnostic event (only when opted in & active).
     */
    fun emitStructuredDiagnostic(
        faultCode: String,
        engineId: String,
        appVersion: String,
        buildType: String,
        moveCount: Int,
        errorCode: Int,
    ): Boolean {
        if (!consentActive.get() || !Sentry.isEnabled()) {
            return false
        }
        if (faultCode !in ALLOWED_FAULTS) {
            return false
        }
        val safeEngine = if (engineId in ALLOWED_ENGINES) engineId else ""
        val safeBt = when (buildType) {
            "release", "debug", "dev" -> buildType
            else -> if (BuildConfig.DEBUG) "debug" else "release"
        }
        val ev = SentryEvent().apply {
            level = SentryLevel.ERROR
            message = Message().apply { message = "jchess:$faultCode" }
            user = null
            setTag("platform", "android")
            setTag("build_type", safeBt)
            setTag("fault_code", faultCode)
            setTag("engine_id", safeEngine.ifEmpty { "none" })
            setExtra("app_version", appVersion.take(32))
            setExtra("move_count", moveCount.coerceIn(0, 100000))
            setExtra("error_code", errorCode.coerceIn(-1000000, 1000000))
        }
        Sentry.captureEvent(ev)
        return true
    }
}
