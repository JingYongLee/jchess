import Foundation
import Sentry

/// Privacy-first, strictly opt-in iOS Sentry controller.
///
/// Enforces:
/// - Zero SDK initialization until authoritative Blood `BoardApp` consent is `OptedIn`.
/// - Immediate gate closure + isolated cache purge on revocation so queued offline envelopes
///   are never transmitted during `SentrySDK.close()` or on subsequent launches.
/// - Auto-sessions, auto-breadcrumbs, app-hang tracking, client reports, tracing, and user IDs disabled.
/// - Strictly allowlisted structured diagnostic events (zero FEN, PGN, handles, paths, or tokens).
final class SentryService {
    private static let allowedFaults: Set<String> = [
        "storage_save_failed",
        "engine_transport_fault",
        "engine_start_failed",
        "maia2_load_failed",
        "ble_protocol_error",
        "manual_test_event",
    ]

    private static let allowedEngines: Set<String> = [
        "",
        "stockfish",
        "patricia",
        "berserk",
        "plentychess",
        "lc0",
        "maia2",
    ]

    private let lock = NSLock()
    private var consentActive = false

    private func isolatedCacheURL() -> URL {
        let base = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask).first
            ?? FileManager.default.temporaryDirectory
        return base.appendingPathComponent("sentry_jchess", isDirectory: true)
    }

    private func purgeIsolatedCache() {
        let dir = isolatedCacheURL()
        try? FileManager.default.removeItem(at: dir)
    }

    private func resolveDsn() -> String {
        if let env = ProcessInfo.processInfo.environment["JCHESS_SENTRY_DSN"]?.trimmingCharacters(in: .whitespacesAndNewlines),
           !env.isEmpty {
            return env
        }
        if let plist = Bundle.main.object(forInfoDictionaryKey: "JChessSentryDSN") as? String {
            return plist.trimmingCharacters(in: .whitespacesAndNewlines)
        }
        return ""
    }

    private func isValidHttpsDsn(_ dsn: String) -> Bool {
        dsn.hasPrefix("https://") && dsn.contains("@") && dsn.count <= 512
    }

    private func isConsentActive() -> Bool {
        lock.lock()
        defer { lock.unlock() }
        return consentActive
    }

    @discardableResult
    func setConsent(enabled: Bool) -> Bool {
        lock.lock()
        if !enabled {
            // Close gate FIRST so any flush attempted during close() is dropped by beforeSend.
            consentActive = false
            lock.unlock()
            SentrySDK.close()
            purgeIsolatedCache()
            return false
        }

        let dsn = resolveDsn()
        guard isValidHttpsDsn(dsn) else {
            consentActive = false
            lock.unlock()
            return false
        }

        let cacheURL = isolatedCacheURL()
        try? FileManager.default.createDirectory(at: cacheURL, withIntermediateDirectories: true)
        consentActive = true
        lock.unlock()

        let version = (Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String) ?? "0.1.0"
        #if DEBUG
        let envName = "debug"
        #else
        let envName = "release"
        #endif

        SentrySDK.start { [weak self] options in
            options.dsn = dsn
            options.releaseName = "jchess@\(version)"
            options.environment = envName
            options.cacheDirectoryPath = cacheURL.path
            options.sendDefaultPii = false
            options.enableAutoSessionTracking = false
            options.enableAutoBreadcrumbTracking = false
            options.sendClientReports = false
            options.enableAppHangTracking = false
            options.tracesSampleRate = 0
            options.attachStacktrace = true
            options.beforeSend = { event in
                guard let self, self.isConsentActive() else {
                    return nil
                }
                event.user = nil
                var tags = event.tags ?? [:]
                tags["platform"] = "ios"
                tags["build_type"] = envName
                event.tags = tags
                return event
            }
        }
        return SentrySDK.isEnabled && isConsentActive()
    }

    func emitStructuredDiagnostic(
        faultCode: String,
        engineId: String,
        appVersion: String,
        buildType: String,
        moveCount: Int,
        errorCode: Int
    ) {
        guard isConsentActive(), SentrySDK.isEnabled else { return }
        guard Self.allowedFaults.contains(faultCode) else { return }
        let safeEngine = Self.allowedEngines.contains(engineId) ? engineId : ""
        let safeBt: String
        switch buildType {
        case "release", "debug", "dev":
            safeBt = buildType
        default:
            #if DEBUG
            safeBt = "debug"
            #else
            safeBt = "release"
            #endif
        }
        let ev = Event(level: .error)
        ev.message = SentryMessage(formatted: "jchess:\(faultCode)")
        ev.user = nil
        ev.tags = [
            "platform": "ios",
            "build_type": safeBt,
            "fault_code": faultCode,
            "engine_id": safeEngine.isEmpty ? "none" : safeEngine,
        ]
        ev.extra = [
            "app_version": String(appVersion.prefix(32)),
            "move_count": max(0, min(moveCount, 100000)),
            "error_code": max(-1000000, min(errorCode, 1000000)),
        ]
        SentrySDK.capture(event: ev)
    }
}
