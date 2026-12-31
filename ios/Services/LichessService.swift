import AuthenticationServices
import CryptoKit
import Foundation
import Security
import UIKit

/// Keychain-backed Lichess PKCE OAuth (`scope=study:read`) + Explorer / Cloud Eval / Tablebase client
/// with a 64-entry LRU cache and `expectedFen` / generation staleness guards.
final class LichessService: NSObject, ASWebAuthenticationPresentationContextProviding {
    static let clientID = "jchess-ios"
    static let callbackScheme = "io.github.jingyonglee.jchess"
    static let redirectURI = "io.github.jingyonglee.jchess://oauth/lichess"

    private let session: URLSession
    private var authSession: ASWebAuthenticationSession?
    private var lruOrder: [String] = []
    private var lruValues: [String: String] = [:]
    private let lruCap = 64

    override init() {
        let cfg = URLSessionConfiguration.default
        cfg.timeoutIntervalForRequest = 12.0
        cfg.httpAdditionalHeaders = ["User-Agent": "jchess-ios/0.1.0"]
        self.session = URLSession(configuration: cfg)
        super.init()
    }

    func presentationAnchor(for session: ASWebAuthenticationSession) -> ASPresentationAnchor {
        UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }
            .flatMap { $0.windows }
            .first { $0.isKeyWindow } ?? ASPresentationAnchor()
    }

    // MARK: - Keychain Token Storage

    func loadToken() -> String? {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: "io.github.jingyonglee.jchess.lichess",
            kSecAttrAccount as String: "oauth_token",
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        var ref: AnyObject?
        guard SecItemCopyMatching(query as CFDictionary, &ref) == errSecSuccess,
              let data = ref as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    func saveToken(_ token: String) {
        deleteToken()
        let attrs: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: "io.github.jingyonglee.jchess.lichess",
            kSecAttrAccount as String: "oauth_token",
            kSecValueData as String: Data(token.utf8),
            kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly,
        ]
        SecItemAdd(attrs as CFDictionary, nil)
    }

    func deleteToken() {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: "io.github.jingyonglee.jchess.lichess",
            kSecAttrAccount as String: "oauth_token",
        ]
        SecItemDelete(query as CFDictionary)
    }

    // MARK: - PKCE OAuth

    func startOAuth(onResult: @escaping (String) -> Void) {
        var bytes = [UInt8](repeating: 0, count: 32)
        _ = SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes)
        let verifier = Data(bytes).base64EncodedString()
            .replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
        let digest = SHA256.hash(data: Data(verifier.utf8))
        let challenge = Data(digest).base64EncodedString()
            .replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")

        var stateBytes = [UInt8](repeating: 0, count: 16)
        _ = SecRandomCopyBytes(kSecRandomDefault, stateBytes.count, &stateBytes)
        let oauthState = Data(stateBytes).base64EncodedString()
            .replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")

        var comps = URLComponents(string: "https://lichess.org/oauth")!
        comps.queryItems = [
            URLQueryItem(name: "response_type", value: "code"),
            URLQueryItem(name: "client_id", value: Self.clientID),
            URLQueryItem(name: "redirect_uri", value: Self.redirectURI),
            URLQueryItem(name: "code_challenge_method", value: "S256"),
            URLQueryItem(name: "code_challenge", value: challenge),
            URLQueryItem(name: "state", value: oauthState),
            URLQueryItem(name: "scope", value: "study:read"),
        ]
        guard let url = comps.url else { return }

        let auth = ASWebAuthenticationSession(url: url, callbackURLScheme: Self.callbackScheme) { [weak self] cbURL, _ in
            guard let self, let cbURL,
                  let items = URLComponents(url: cbURL, resolvingAgainstBaseURL: false)?.queryItems,
                  let cbState = items.first(where: { $0.name == "state" })?.value,
                  cbState == oauthState,
                  let code = items.first(where: { $0.name == "code" })?.value else {
                onResult("LICHESS_SIGNED_OUT")
                return
            }
            self.exchangeCode(code: code, verifier: verifier, onResult: onResult)
        }
        auth.presentationContextProvider = self
        auth.prefersEphemeralWebBrowserSession = false
        self.authSession = auth
        auth.start()
    }

    private func exchangeCode(code: String, verifier: String, onResult: @escaping (String) -> Void) {
        var req = URLRequest(url: URL(string: "https://lichess.org/api/token")!)
        req.httpMethod = "POST"
        req.setValue("application/x-www-form-urlencoded", forHTTPHeaderField: "Content-Type")
        var body = URLComponents()
        body.queryItems = [
            URLQueryItem(name: "grant_type", value: "authorization_code"),
            URLQueryItem(name: "code", value: code),
            URLQueryItem(name: "code_verifier", value: verifier),
            URLQueryItem(name: "redirect_uri", value: Self.redirectURI),
            URLQueryItem(name: "client_id", value: Self.clientID),
        ]
        req.httpBody = body.percentEncodedQuery?.data(using: .utf8)
        session.dataTask(with: req) { [weak self] data, _, _ in
            guard let self, let data,
                  let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let token = obj["access_token"] as? String, !token.isEmpty else {
                onResult("LICHESS_SIGNED_OUT")
                return
            }
            self.saveToken(token)
            self.fetchUsername(token: token, onResult: onResult)
        }.resume()
    }

    private func fetchUsername(token: String, onResult: @escaping (String) -> Void) {
        var req = URLRequest(url: URL(string: "https://lichess.org/api/account")!)
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        session.dataTask(with: req) { data, _, _ in
            if let data,
               let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
               let user = obj["username"] as? String, !user.isEmpty {
                onResult("LICHESS_AUTH|\(user)")
            } else {
                onResult("LICHESS_AUTH|Connected")
            }
        }.resume()
    }

    // MARK: - LRU Cached HTTP Queries

    private func lruGet(_ key: String) -> String? {
        guard let v = lruValues[key] else { return nil }
        if let idx = lruOrder.firstIndex(of: key) {
            lruOrder.remove(at: idx)
            lruOrder.append(key)
        }
        return v
    }

    private func lruPut(_ key: String, _ val: String) {
        if lruValues[key] == nil && lruOrder.count >= lruCap {
            let evict = lruOrder.removeFirst()
            lruValues.removeValue(forKey: evict)
        }
        lruValues[key] = val
        if let idx = lruOrder.firstIndex(of: key) {
            lruOrder.remove(at: idx)
        }
        lruOrder.append(key)
    }

    func fetchCloudEval(gen: String, fen: String, onResult: @escaping (String) -> Void) {
        let key = "ce|\(fen)"
        if let cached = lruGet(key) {
            onResult("CLOUD_EVAL|\(gen)|\(fen)|\(cached)")
            return
        }
        var comps = URLComponents(string: "https://lichess.org/api/cloud-eval")!
        comps.queryItems = [
            URLQueryItem(name: "fen", value: fen),
            URLQueryItem(name: "multiPv", value: "1"),
        ]
        guard let url = comps.url else { return }
        var req = URLRequest(url: url)
        req.setValue("application/json", forHTTPHeaderField: "Accept")
        if let tok = loadToken() { req.setValue("Bearer \(tok)", forHTTPHeaderField: "Authorization") }
        session.dataTask(with: req) { [weak self] data, resp, _ in
            guard let http = resp as? HTTPURLResponse, http.statusCode == 200,
                  let data,
                  let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let pvs = obj["pvs"] as? [[String: Any]], let pv0 = pvs.first,
                  let moves = pv0["moves"] as? String, !moves.isEmpty else { return }
            let depth = obj["depth"] as? Int ?? 30
            let cp: Int
            if let c = pv0["cp"] as? Int {
                cp = c
            } else if let m = pv0["mate"] as? Int {
                cp = m > 0 ? 9999 : -9999
            } else {
                cp = 0
            }
            let payload = "CLOUD_EVAL_OK|\(depth)|\(cp)|\(moves)"
            self?.lruPut(key, payload)
            onResult("CLOUD_EVAL|\(gen)|\(fen)|\(payload)")
        }.resume()
    }

    func fetchTablebase(fen: String, onResult: @escaping (String) -> Void) {
        let key = "tb|\(fen)"
        if let cached = lruGet(key) {
            onResult("TABLEBASE|\(fen)|\(cached)")
            return
        }
        var comps = URLComponents(string: "https://tablebase.lichess.org/standard")!
        comps.queryItems = [
            URLQueryItem(name: "fen", value: fen),
            URLQueryItem(name: "dtc", value: "never"),
        ]
        guard let url = comps.url else {
            onResult("TABLEBASE|\(fen)|TB_ERR")
            return
        }
        var req = URLRequest(url: url)
        req.setValue("application/json", forHTTPHeaderField: "Accept")
        session.dataTask(with: req) { [weak self] data, resp, _ in
            guard let http = resp as? HTTPURLResponse, http.statusCode == 200,
                  let data,
                  let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
                onResult("TABLEBASE|\(fen)|TB_ERR")
                return
            }
            let cat = obj["category"] as? String ?? "unknown"
            let dtz = obj["dtz"] as? Int ?? 0
            var rows: [String] = []
            if let moves = obj["moves"] as? [[String: Any]] {
                for m in moves.prefix(8) {
                    let san = m["san"] as? String ?? ""
                    let uci = m["uci"] as? String ?? ""
                    let mc = m["category"] as? String ?? ""
                    let md = m["dtz"] as? Int ?? 0
                    if !san.isEmpty && !uci.isEmpty {
                        rows.append("\(san):\(uci):\(mc):\(md)")
                    }
                }
            }
            let payload = "TB_OK|\(cat)|\(dtz)|\(rows.joined(separator: ","))"
            self?.lruPut(key, payload)
            onResult("TABLEBASE|\(fen)|\(payload)")
        }.resume()
    }

    private func isOfflineError(_ err: Error?) -> Bool {
        guard let ns = err as NSError?, ns.domain == NSURLErrorDomain else { return false }
        return ns.code == NSURLErrorNotConnectedToInternet
            || ns.code == NSURLErrorCannotFindHost
            || ns.code == NSURLErrorNetworkConnectionLost
            || ns.code == NSURLErrorDataNotAllowed
    }

    func fetchExplorer(endpoint: String, fen: String, gen: String = "0", extraQuery: [URLQueryItem] = [], onResult: @escaping (String) -> Void) {
        let genPrefix = "MASTERS|GEN|\(gen)|"
        let key = "ex|\(endpoint)|\(extraQuery.map { "\($0.name)=\($0.value ?? "")" }.joined(separator: "&"))|\(fen)"
        if let cached = lruGet(key) {
            onResult("\(genPrefix)\(cached)")
            return
        }
        var comps = URLComponents(string: "https://explorer.lichess.org/\(endpoint)")!
        var items = [URLQueryItem(name: "fen", value: fen), URLQueryItem(name: "moves", value: "5")]
        items.append(contentsOf: extraQuery)
        comps.queryItems = items
        guard let url = comps.url else {
            onResult("\(genPrefix)MASTERS_ERR")
            return
        }
        var req = URLRequest(url: url)
        req.setValue("application/json", forHTTPHeaderField: "Accept")
        if let tok = loadToken() { req.setValue("Bearer \(tok)", forHTTPHeaderField: "Authorization") }
        session.dataTask(with: req) { [weak self] data, resp, err in
            guard let http = resp as? HTTPURLResponse else {
                let code = (self?.isOfflineError(err) == true) ? "MASTERS_OFFLINE" : "MASTERS_ERR"
                onResult("\(genPrefix)\(code)")
                return
            }
            if http.statusCode == 429 {
                onResult("\(genPrefix)MASTERS_429")
                return
            }
            if http.statusCode == 401 {
                onResult("\(genPrefix)MASTERS_401")
                return
            }
            if http.statusCode == 403 {
                onResult("\(genPrefix)MASTERS_403")
                return
            }
            guard (200...299).contains(http.statusCode), let data,
                  let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
                onResult("\(genPrefix)MASTERS_ERR")
                return
            }
            var lines: [String] = ["MASTERS_OK"]
            if let moves = obj["moves"] as? [[String: Any]] {
                for m in moves.prefix(5) {
                    let w = m["white"] as? Int ?? 0
                    let d = m["draws"] as? Int ?? 0
                    let b = m["black"] as? Int ?? 0
                    let tot = max(1, w + d + b)
                    let wp = (w * 100) / tot
                    let dp = (d * 100) / tot
                    let bp = max(0, 100 - wp - dp)
                    let san = m["san"] as? String ?? ""
                    let uci = m["uci"] as? String ?? ""
                    lines.append("\(san)|\(uci)|\(tot)|\(wp)/\(dp)/\(bp)%|\(wp)|\(dp)|\(bp)")
                }
            }
            if let topGames = obj["topGames"] as? [[String: Any]] {
                for g in topGames.prefix(4) {
                    let gid = g["id"] as? String ?? ""
                    if gid.isEmpty { continue }
                    let wName = ((g["white"] as? [String: Any])?["name"] as? String ?? "White").components(separatedBy: ",").first ?? "White"
                    let bName = ((g["black"] as? [String: Any])?["name"] as? String ?? "Black").components(separatedBy: ",").first ?? "Black"
                    let yr = (g["year"] as? Int).map(String.init) ?? ""
                    let res: String
                    switch g["winner"] as? String {
                    case "white": res = "1-0"
                    case "black": res = "0-1"
                    default: res = "1/2"
                    }
                    lines.append("G|\(gid)|\(wName)|\(bName)|\(yr)|\(res)")
                }
            }
            let payload = lines.joined(separator: "\n") + "\n"
            self?.lruPut(key, payload)
            onResult("\(genPrefix)\(payload)")
        }.resume()
    }

    func fetchPlayerExplorer(username: String, color: String, fen: String, gen: String = "0", onResult: @escaping (String) -> Void) {
        let genPrefix = "MASTERS|GEN|\(gen)|"
        let safeColor = (color == "black") ? "black" : "white"
        let key = "player|\(username.lowercased())|\(safeColor)|\(fen)"
        if let cached = lruGet(key) {
            onResult("\(genPrefix)\(cached)")
            return
        }
        var comps = URLComponents(string: "https://explorer.lichess.org/player")!
        comps.queryItems = [
            URLQueryItem(name: "player", value: username),
            URLQueryItem(name: "color", value: safeColor),
            URLQueryItem(name: "fen", value: fen),
            URLQueryItem(name: "recentGames", value: "4"),
        ]
        guard let url = comps.url else {
            onResult("\(genPrefix)MASTERS_ERR")
            return
        }
        var req = URLRequest(url: url)
        req.setValue("application/x-ndjson", forHTTPHeaderField: "Accept")
        if let tok = loadToken() { req.setValue("Bearer \(tok)", forHTTPHeaderField: "Authorization") }
        session.dataTask(with: req) { [weak self] data, resp, err in
            guard let http = resp as? HTTPURLResponse else {
                let code = (self?.isOfflineError(err) == true) ? "MASTERS_OFFLINE" : "MASTERS_ERR"
                onResult("\(genPrefix)\(code)")
                return
            }
            if http.statusCode == 429 {
                onResult("\(genPrefix)MASTERS_429")
                return
            }
            if http.statusCode == 401 {
                onResult("\(genPrefix)MASTERS_401")
                return
            }
            if http.statusCode == 403 {
                onResult("\(genPrefix)MASTERS_403")
                return
            }
            guard (200...299).contains(http.statusCode), let data,
                  let body = String(data: data, encoding: .utf8) else {
                onResult("\(genPrefix)MASTERS_ERR")
                return
            }
            var lastJsonLine = ""
            for rawLine in body.split(separator: "\n") {
                let t = rawLine.trimmingCharacters(in: .whitespacesAndNewlines)
                if t.hasPrefix("{") {
                    lastJsonLine = t
                }
            }
            var lines: [String] = ["USER_GAMES_OK"]
            if !lastJsonLine.isEmpty,
               let lineData = lastJsonLine.data(using: .utf8),
               let obj = try? JSONSerialization.jsonObject(with: lineData) as? [String: Any] {
                if let moves = obj["moves"] as? [[String: Any]] {
                    for m in moves.prefix(5) {
                        let w = m["white"] as? Int ?? 0
                        let d = m["draws"] as? Int ?? 0
                        let b = m["black"] as? Int ?? 0
                        let tot = max(1, w + d + b)
                        let wp = (w * 100) / tot
                        let dp = (d * 100) / tot
                        let bp = max(0, 100 - wp - dp)
                        let san = m["san"] as? String ?? ""
                        let uci = m["uci"] as? String ?? ""
                        lines.append("\(san)|\(uci)|\(tot)|\(wp)/\(dp)/\(bp)%|\(wp)|\(dp)|\(bp)")
                    }
                }
                if let recentGames = obj["recentGames"] as? [[String: Any]] {
                    for g in recentGames.prefix(4) {
                        let gid = g["id"] as? String ?? ""
                        if gid.isEmpty { continue }
                        let wName = (g["white"] as? [String: Any])?["name"] as? String ?? "White"
                        let bName = (g["black"] as? [String: Any])?["name"] as? String ?? "Black"
                        let yr = (g["year"] as? Int).map(String.init) ?? ""
                        let res: String
                        switch g["winner"] as? String {
                        case "white": res = "1-0"
                        case "black": res = "0-1"
                        default: res = "1/2"
                        }
                        lines.append("G|\(gid)|\(wName)|\(bName)|\(yr)|\(res)")
                    }
                }
            }
            let payload = lines.joined(separator: "\n") + "\n"
            self?.lruPut(key, payload)
            onResult("\(genPrefix)\(payload)")
        }.resume()
    }

    private let cooldownLock = NSLock()
    private var lichessCooldownUntil: Date = .distantPast

    private func isRateLimited() -> Bool {
        cooldownLock.lock()
        defer { cooldownLock.unlock() }
        return Date() < lichessCooldownUntil
    }

    private func record429(_ http: HTTPURLResponse) {
        let raw = http.value(forHTTPHeaderField: "Retry-After")?.trimmingCharacters(in: .whitespacesAndNewlines)
        let sec = max(60.0, min(Double(raw ?? "") ?? 60.0, 3600.0))
        cooldownLock.lock()
        lichessCooldownUntil = Date().addingTimeInterval(sec)
        cooldownLock.unlock()
    }

    private func fetchPgnForClipboard(url: URL, includeAuth: Bool, onResult: @escaping (String) -> Void) {
        if isRateLimited() {
            onResult("CLIP_ERR|RATE_LIMIT")
            return
        }
        var req = URLRequest(url: url)
        req.setValue("application/x-chess-pgn", forHTTPHeaderField: "Accept")
        if includeAuth, let tok = loadToken() {
            req.setValue("Bearer \(tok)", forHTTPHeaderField: "Authorization")
        }
        session.dataTask(with: req) { [weak self] data, resp, _ in
            guard let http = resp as? HTTPURLResponse else {
                onResult("CLIP_ERR|FETCH")
                return
            }
            if http.statusCode == 429 {
                self?.record429(http)
                onResult("CLIP_ERR|RATE_LIMIT")
                return
            }
            guard http.statusCode == 200,
                  let data,
                  data.count <= 2 * 1024 * 1024,
                  let pgn = String(data: data, encoding: .utf8)?.trimmingCharacters(in: .whitespacesAndNewlines),
                  ClipboardClassifier.isValidPgnBody(pgn) else {
                onResult("CLIP_ERR|FETCH")
                return
            }
            onResult("CLIP_IN|\(pgn)")
        }.resume()
    }

    func fetchPublicGame(id: String, onResult: @escaping (String) -> Void) {
        guard let url = URL(string: "https://lichess.org/game/export/\(id)?clocks=true&evals=false&opening=true") else {
            onResult("CLIP_ERR|INVALID")
            return
        }
        fetchPgnForClipboard(url: url, includeAuth: false, onResult: onResult)
    }

    func fetchStudy(studyId: String, chapterId: String, onResult: @escaping (String) -> Void) {
        let path = chapterId.isEmpty ? "\(studyId).pgn" : "\(studyId)/\(chapterId).pgn"
        guard let url = URL(string: "https://lichess.org/api/study/\(path)?clocks=true&comments=true") else {
            onResult("CLIP_ERR|INVALID")
            return
        }
        fetchPgnForClipboard(url: url, includeAuth: true, onResult: onResult)
    }

    func fetchMasterGame(id: String, onResult: @escaping (String) -> Void) {
        let safe = id.filter { $0.isLetter || $0.isNumber || $0 == "-" || $0 == "_" }
        guard !safe.isEmpty, let url = URL(string: "https://lichess.org/game/export/\(safe)?evals=0&clocks=1") else {
            onResult("CLIP_ERR|FETCH")
            return
        }
        if isRateLimited() {
            onResult("CLIP_ERR|RATE_LIMIT")
            return
        }
        var req = URLRequest(url: url)
        req.setValue("application/x-chess-pgn", forHTTPHeaderField: "Accept")
        session.dataTask(with: req) { [weak self] data, resp, _ in
            guard let http = resp as? HTTPURLResponse else {
                onResult("CLIP_ERR|FETCH")
                return
            }
            if http.statusCode == 429 {
                self?.record429(http)
                onResult("CLIP_ERR|RATE_LIMIT")
                return
            }
            guard http.statusCode == 200,
                  let data else {
                onResult("CLIP_ERR|FETCH")
                return
            }
            if data.count > 2 * 1024 * 1024 {
                onResult("CLIP_ERR|TOO_LARGE")
                return
            }
            guard let pgn = String(data: data, encoding: .utf8),
                  ClipboardClassifier.isValidPgnBody(pgn) else {
                onResult("CLIP_ERR|FETCH")
                return
            }
            onResult("LOAD_GAME|\(pgn)")
        }.resume()
    }
}
