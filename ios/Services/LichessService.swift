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

        var comps = URLComponents(string: "https://lichess.org/oauth")!
        comps.queryItems = [
            URLQueryItem(name: "response_type", value: "code"),
            URLQueryItem(name: "client_id", value: Self.clientID),
            URLQueryItem(name: "redirect_uri", value: Self.redirectURI),
            URLQueryItem(name: "code_challenge_method", value: "S256"),
            URLQueryItem(name: "code_challenge", value: challenge),
            URLQueryItem(name: "scope", value: "study:read"),
        ]
        guard let url = comps.url else { return }

        let auth = ASWebAuthenticationSession(url: url, callbackURLScheme: Self.callbackScheme) { [weak self] cbURL, _ in
            guard let self, let cbURL,
                  let code = URLComponents(url: cbURL, resolvingAgainstBaseURL: false)?
                      .queryItems?.first(where: { $0.name == "code" })?.value else {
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
            URLQueryItem(name: "multiPv", value: "3"),
        ]
        guard let url = comps.url else { return }
        var req = URLRequest(url: url)
        if let tok = loadToken() { req.setValue("Bearer \(tok)", forHTTPHeaderField: "Authorization") }
        session.dataTask(with: req) { [weak self] data, resp, _ in
            guard let http = resp as? HTTPURLResponse, http.statusCode == 200,
                  let data, let body = String(data: data, encoding: .utf8) else { return }
            self?.lruPut(key, body)
            onResult("CLOUD_EVAL|\(gen)|\(fen)|\(body)")
        }.resume()
    }

    func fetchTablebase(fen: String, onResult: @escaping (String) -> Void) {
        let key = "tb|\(fen)"
        if let cached = lruGet(key) {
            onResult("TABLEBASE|\(fen)|\(cached)")
            return
        }
        var comps = URLComponents(string: "https://tablebase.lichess.ovh/standard")!
        comps.queryItems = [URLQueryItem(name: "fen", value: fen)]
        guard let url = comps.url else { return }
        session.dataTask(with: url) { [weak self] data, resp, _ in
            guard let http = resp as? HTTPURLResponse, http.statusCode == 200,
                  let data, let body = String(data: data, encoding: .utf8) else { return }
            self?.lruPut(key, body)
            onResult("TABLEBASE|\(fen)|\(body)")
        }.resume()
    }

    func fetchMasterGame(id: String, onResult: @escaping (String) -> Void) {
        let safe = id.filter { $0.isLetter || $0.isNumber || $0 == "-" || $0 == "_" }
        guard !safe.isEmpty, let url = URL(string: "https://lichess.org/game/export/\(safe)?evals=0&clocks=1") else { return }
        var req = URLRequest(url: url)
        req.setValue("application/x-chess-pgn", forHTTPHeaderField: "Accept")
        session.dataTask(with: req) { data, resp, _ in
            guard let http = resp as? HTTPURLResponse, http.statusCode == 200,
                  let data, let pgn = String(data: data, encoding: .utf8), !pgn.isEmpty else { return }
            onResult("LOAD_GAME|\(pgn)")
        }.resume()
    }
}
