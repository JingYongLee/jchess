package io.github.jingyonglee.jchess

import android.content.Context
import io.sentry.Sentry
import io.sentry.SentryEvent
import io.sentry.SentryLevel
import io.sentry.android.core.SentryAndroid
import io.sentry.protocol.Message
import java.io.File
import java.net.URI
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Privacy-first, strictly opt-in Android Sentry controller (Slice 1 hardened).
 *
 * Enforces:
 * - Zero auto-init (manifest providers stripped); single serialized process owner.
 * - Structured-only fault events in v1: automatic uncaught crashes, ANR, stacks, screenshots,
 *   view hierarchy, auto-sessions, breadcrumbs, traces, client reports, offline disk cache,
 *   and default PII are explicitly disabled.
 * - `beforeSend` reconstructs a clean event from allowlisted fields only and drops everything else.
 */
object SentryController {
    private const val CACHE_DIR_NAME = "sentry_jchess"
    private val PUBLIC_KEY_RE = Regex("^[A-Za-z0-9]+$")
    private val PROJECT_ID_RE = Regex("^/[0-9]+$")
    private val VERSION_RE = Regex("^[0-9]+\\.[0-9]+\\.[0-9]+$")

    internal val ALLOWED_FAULTS = setOf(
        "storage_save_failed",
        "engine_transport_fault",
        "engine_start_failed",
        "maia2_load_failed",
        "ble_protocol_error",
        "manual_test_event",
        "tree_cursor_oob",
        "game_tab_oob",
        "review_idx_oob",
        "sheet_stack_overflow",
        "broadcast_live_head_oob",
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
    private var activeDsn: String = ""

    internal fun isValidHttpsDsn(dsn: String): Boolean {
        val t = dsn.trim()
        if (t.isEmpty() || t.length > 512) return false
        return runCatching {
            val uri = URI(t)
            if (!uri.scheme.equals("https", ignoreCase = true)) return@runCatching false
            if (uri.query != null || uri.fragment != null) return@runCatching false
            val host = uri.host?.lowercase() ?: return@runCatching false
            if (host != "sentry.io" && !host.endsWith(".sentry.io")) return@runCatching false
            val userInfo = uri.userInfo ?: return@runCatching false
            if (userInfo.contains(":") || !PUBLIC_KEY_RE.matches(userInfo)) return@runCatching false
            val path = uri.path ?: return@runCatching false
            PROJECT_ID_RE.matches(path)
        }.getOrDefault(false)
    }

    internal fun purgeCacheDir(cacheRoot: File): Boolean {
        val dir = File(cacheRoot, CACHE_DIR_NAME)
        return if (dir.exists()) dir.deleteRecursively() && !dir.exists() else true
    }

    /**
     * Reconstructs a clean structured-only event from allowlisted fields and drops everything else
     * (including uncaught exceptions, breadcrumbs, user identity, contexts, and unknown faults).
     */
    internal fun sanitizeEventForPrivacy(event: SentryEvent): SentryEvent? {
        if (!consentActive.get()) {
            return null
        }
        val faultCode = event.getTag("fault_code") ?: return null
        if (faultCode !in ALLOWED_FAULTS) {
            return null
        }
        val rawEng = event.getTag("engine_id") ?: "none"
        val safeEngine = if (rawEng in ALLOWED_ENGINES && rawEng.isNotEmpty()) rawEng else "none"
        val rawVer = event.getExtra("app_version")?.toString()?.trim() ?: ""
        val safeVer = if (VERSION_RE.matches(rawVer)) rawVer else BuildConfig.VERSION_NAME
        val moveCount = (event.getExtra("move_count") as? Number)?.toInt()?.coerceIn(0, 100000) ?: 0
        val errorCode = (event.getExtra("error_code") as? Number)?.toInt()?.coerceIn(-1000000, 1000000) ?: 0
        val safeBt = if (BuildConfig.DEBUG) "debug" else "release"

        return SentryEvent().apply {
            level = SentryLevel.ERROR
            message = Message().apply { message = "jchess:$faultCode" }
            user = null
            setTag("platform", "android")
            setTag("build_type", safeBt)
            setTag("fault_code", faultCode)
            setTag("engine_id", safeEngine)
            setExtra("app_version", safeVer)
            setExtra("move_count", moveCount)
            setExtra("error_code", errorCode)
        }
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
            activeDsn = ""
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

        // Idempotent when already initialized with the same DSN
        if (Sentry.isEnabled() && activeDsn == dsn) {
            consentActive.set(true)
            return true
        }
        if (Sentry.isEnabled() && activeDsn != dsn) {
            consentActive.set(false)
            runCatching { Sentry.close() }
            activeDsn = ""
        }

        // Purge any legacy unsanitized cache directory before init; keep offline cache disabled in v1.
        if (!purgeCacheDir(cacheRoot)) {
            consentActive.set(false)
            return false
        }

        val initialized = runCatching {
            SentryAndroid.init(context.applicationContext) { options ->
                options.dsn = dsn
                options.release = "jchess@${BuildConfig.VERSION_NAME}"
                options.environment = if (BuildConfig.DEBUG) "debug" else "release"
                options.cacheDirPath = null
                options.isEnableUncaughtExceptionHandler = false
                options.isAnrEnabled = false
                options.isEnableAutoSessionTracking = false
                options.isEnableActivityLifecycleBreadcrumbs = false
                options.isEnableAppLifecycleBreadcrumbs = false
                options.isEnableSystemEventBreadcrumbs = false
                options.isEnableAppComponentBreadcrumbs = false
                options.isEnableUserInteractionBreadcrumbs = false
                options.isEnableNetworkEventBreadcrumbs = false
                options.maxBreadcrumbs = 0
                options.isSendClientReports = false
                options.tracesSampleRate = 0.0
                options.isAttachStacktrace = false
                options.isAttachScreenshot = false
                options.isAttachViewHierarchy = false
                options.setBeforeSend { event, _ -> sanitizeEventForPrivacy(event) }
            }
            Sentry.isEnabled()
        }.getOrDefault(false)

        if (!initialized) {
            consentActive.set(false)
            activeDsn = ""
            return false
        }
        activeDsn = dsn
        consentActive.set(true)
        return true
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
