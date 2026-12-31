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
        "tree_cursor_oob",
        "game_tab_oob",
        "review_idx_oob",
        "sheet_stack_overflow",
        "broadcast_live_head_oob",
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

    private static let sharedLock = NSLock()
    private static let sdkLock = NSLock()
    private static var consentActive = false
    private static var activeDsn = ""

    private func isolatedCacheURL() -> URL {
        let base = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask).first
            ?? FileManager.default.temporaryDirectory
        return base.appendingPathComponent("sentry_jchess", isDirectory: true)
    }

    @discardableResult
    private func purgeIsolatedCache() -> Bool {
        let dir = isolatedCacheURL()
        if !FileManager.default.fileExists(atPath: dir.path) {
            return true
        }
        do {
            try FileManager.default.removeItem(at: dir)
            return !FileManager.default.fileExists(atPath: dir.path)
        } catch {
            return false
        }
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
        let t = dsn.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !t.isEmpty, t.count <= 512, let comps = URLComponents(string: t) else { return false }
        guard comps.scheme?.lowercased() == "https",
              comps.password == nil,
              comps.query == nil,
              comps.fragment == nil,
              let host = comps.host?.lowercased(),
              (host == "sentry.io" || host.hasSuffix(".sentry.io")),
              let user = comps.user,
              !user.isEmpty,
              user.allSatisfy({ $0.isASCII && ($0.isLetter || $0.isNumber) }) else {
            return false
        }
        let segs = comps.path.split(separator: "/")
        return segs.count == 1 && segs[0].allSatisfy({ $0.isASCII && $0.isNumber })
    }

    private func isConsentActive() -> Bool {
        Self.sharedLock.lock()
        defer { Self.sharedLock.unlock() }
        return Self.consentActive
    }

    @discardableResult
    func setConsent(enabled: Bool) -> Bool {
        Self.sdkLock.lock()
        defer { Self.sdkLock.unlock() }

        if !enabled {
            // Close gate FIRST under leaf lock so any flush attempted during close() is dropped by beforeSend
            // without ever acquiring sdkLock (preventing non-reentrant NSLock deadlock).
            Self.sharedLock.lock()
            Self.consentActive = false
            Self.activeDsn = ""
            Self.sharedLock.unlock()
            SentrySDK.close()
            _ = purgeIsolatedCache()
            return false
        }

        let dsn = resolveDsn()
        guard isValidHttpsDsn(dsn) else {
            Self.sharedLock.lock()
            Self.consentActive = false
            Self.sharedLock.unlock()
            return false
        }

        Self.sharedLock.lock()
        let curDsn = Self.activeDsn
        Self.sharedLock.unlock()

        if SentrySDK.isEnabled && curDsn == dsn {
            Self.sharedLock.lock()
            Self.consentActive = true
            Self.sharedLock.unlock()
            return true
        }
        if SentrySDK.isEnabled && curDsn != dsn {
            Self.sharedLock.lock()
            Self.consentActive = false
            Self.activeDsn = ""
            Self.sharedLock.unlock()
            SentrySDK.close()
        }

        guard purgeIsolatedCache() else {
            Self.sharedLock.lock()
            Self.consentActive = false
            Self.sharedLock.unlock()
            return false
        }

        let version = (Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String) ?? "0.1.0"
        #if DEBUG
        let envName = "debug"
        #else
        let envName = "release"
        #endif

        let cacheURL = isolatedCacheURL()
        SentrySDK.start { options in
            options.dsn = dsn
            options.releaseName = "jchess@\(version)"
            options.environment = envName
            options.cacheDirectoryPath = cacheURL.path
            options.sendDefaultPii = false
            options.enableCrashHandler = false
            options.enableWatchdogTerminationTracking = false
            options.enableAppHangTracking = false
            options.enableAutoSessionTracking = false
            options.enableAutoBreadcrumbTracking = false
            options.maxBreadcrumbs = 0
            options.sendClientReports = false
            options.tracesSampleRate = 0
            options.attachStacktrace = false
            options.attachScreenshot = false
            options.attachViewHierarchy = false
            options.beforeSend = { event in
                Self.sharedLock.lock()
                let allowed = Self.consentActive
                Self.sharedLock.unlock()
                guard allowed,
                      let faultCode = event.tags?["fault_code"],
                      Self.allowedFaults.contains(faultCode) else {
                    return nil
                }
                let rawEng = event.tags?["engine_id"] ?? "none"
                let safeEng = (Self.allowedEngines.contains(rawEng) && !rawEng.isEmpty) ? rawEng : "none"
                let clean = Event(level: .error)
                clean.message = SentryMessage(formatted: "jchess:\(faultCode)")
                clean.user = nil
                clean.tags = [
                    "platform": "ios",
                    "build_type": envName,
                    "fault_code": faultCode,
                    "engine_id": safeEng,
                ]
                var safeExtra: [String: Any] = ["app_version": version]
                if let mc = event.extra?["move_count"] as? Int {
                    safeExtra["move_count"] = max(0, min(mc, 100000))
                }
                if let ec = event.extra?["error_code"] as? Int {
                    safeExtra["error_code"] = max(-1000000, min(ec, 1000000))
                }
                clean.extra = safeExtra
                return clean
            }
        }
        guard SentrySDK.isEnabled else {
            Self.sharedLock.lock()
            Self.consentActive = false
            Self.activeDsn = ""
            Self.sharedLock.unlock()
            return false
        }
        Self.sharedLock.lock()
        Self.activeDsn = dsn
        Self.consentActive = true
        Self.sharedLock.unlock()
        return true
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
