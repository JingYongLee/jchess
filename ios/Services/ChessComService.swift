import Foundation

/// Chess.com PubAPI on-demand archives & monthly games client.
final class ChessComService {
    private let session: URLSession

    init() {
        let cfg = URLSessionConfiguration.default
        cfg.timeoutIntervalForRequest = 12.0
        cfg.httpAdditionalHeaders = ["User-Agent": "jchess-ios/0.1.0 (contact: jchess)"]
        self.session = URLSession(configuration: cfg)
    }

    func fetchArchives(username: String, onResult: @escaping (String) -> Void) {
        let clean = username.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            .filter { $0.isLetter || $0.isNumber || $0 == "_" || $0 == "-" }
        guard !clean.isEmpty,
              let url = URL(string: "https://api.chess.com/pub/player/\(clean)/games/archives") else {
            onResult("CHESSCOM|CC_ERR|Invalid username")
            return
        }
        session.dataTask(with: url) { data, resp, _ in
            guard let http = resp as? HTTPURLResponse else {
                onResult("CHESSCOM|CC_ERR|Network error")
                return
            }
            if http.statusCode == 404 {
                onResult("CHESSCOM|CC_ERR|User not found")
                return
            }
            guard http.statusCode == 200, let data,
                  let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let archives = obj["archives"] as? [String] else {
                onResult("CHESSCOM|CC_ERR|HTTP \(http.statusCode)")
                return
            }
            let months = archives.reversed().prefix(12).compactMap { urlStr -> String? in
                let parts = urlStr.split(separator: "/")
                guard parts.count >= 2 else { return nil }
                return "\(parts[parts.count - 2])-\(parts[parts.count - 1])"
            }
            onResult("CHESSCOM|CC_ARCHIVES|\(months.joined(separator: ","))")
        }.resume()
    }

    func fetchMonthGames(username: String, yearMonth: String, onResult: @escaping (String) -> Void) {
        let clean = username.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            .filter { $0.isLetter || $0.isNumber || $0 == "_" || $0 == "-" }
        let ym = yearMonth.split(separator: "-")
        guard !clean.isEmpty, ym.count == 2,
              let url = URL(string: "https://api.chess.com/pub/player/\(clean)/games/\(ym[0])/\(ym[1])") else {
            onResult("CHESSCOM|CC_ERR|Invalid archive")
            return
        }
        session.dataTask(with: url) { data, resp, _ in
            guard let http = resp as? HTTPURLResponse, http.statusCode == 200, let data,
                  let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let games = obj["games"] as? [[String: Any]] else {
                onResult("CHESSCOM|CC_ERR|Failed to load games")
                return
            }
            var rows: [String] = []
            for g in games.reversed().prefix(40) {
                let w = (g["white"] as? [String: Any])?["username"] as? String ?? "White"
                let b = (g["black"] as? [String: Any])?["username"] as? String ?? "Black"
                let tc = g["time_class"] as? String ?? "rapid"
                let rules = g["rules"] as? String ?? "chess"
                let pgn = (g["pgn"] as? String ?? "").replacingOccurrences(of: "\n", with: " ").replacingOccurrences(of: "|", with: " ")
                rows.append("\(w)~\(b)~\(tc)~\(rules)~\(pgn)")
            }
            onResult("CHESSCOM|CC_GAMES|\(rows.joined(separator: "|"))")
        }.resume()
    }
}
