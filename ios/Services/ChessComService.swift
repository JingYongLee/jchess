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
            onResult("CHESSCOM|CHESSCOM_ERR|INVALID|Invalid username")
            return
        }
        session.dataTask(with: url) { data, resp, _ in
            guard let http = resp as? HTTPURLResponse else {
                onResult("CHESSCOM|CHESSCOM_ERR|NET|Network error")
                return
            }
            if http.statusCode == 404 {
                onResult("CHESSCOM|CHESSCOM_ERR|NOT_FOUND|User not found")
                return
            }
            if http.statusCode == 429 {
                onResult("CHESSCOM|CHESSCOM_ERR|429|Rate limited by Chess.com")
                return
            }
            guard http.statusCode == 200, let data,
                  let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let archives = obj["archives"] as? [String] else {
                onResult("CHESSCOM|CHESSCOM_ERR|HTTP|HTTP \(http.statusCode)")
                return
            }
            let months = archives.reversed().prefix(12).compactMap { urlStr -> String? in
                let parts = urlStr.split(separator: "/")
                guard parts.count >= 2 else { return nil }
                return "\(parts[parts.count - 2])/\(parts[parts.count - 1])"
            }
            onResult("CHESSCOM|CHESSCOM_ARCHIVES|\(clean)|\(months.joined(separator: ","))")
        }.resume()
    }

    func fetchMonthGames(username: String, yearMonth: String, onResult: @escaping (String) -> Void) {
        let clean = username.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            .filter { $0.isLetter || $0.isNumber || $0 == "_" || $0 == "-" }
        let normalizedYm = yearMonth.replacingOccurrences(of: "-", with: "/")
        let ym = normalizedYm.split(separator: "/")
        guard !clean.isEmpty, ym.count == 2,
              let url = URL(string: "https://api.chess.com/pub/player/\(clean)/games/\(ym[0])/\(ym[1])") else {
            onResult("CHESSCOM|CHESSCOM_ERR|INVALID|Invalid archive")
            return
        }
        session.dataTask(with: url) { data, resp, _ in
            guard let http = resp as? HTTPURLResponse else {
                onResult("CHESSCOM|CHESSCOM_ERR|NET|Network error")
                return
            }
            if http.statusCode == 429 {
                onResult("CHESSCOM|CHESSCOM_ERR|429|Rate limited by Chess.com")
                return
            }
            guard http.statusCode == 200, let data,
                  let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let games = obj["games"] as? [[String: Any]] else {
                onResult("CHESSCOM|CHESSCOM_ERR|HTTP|Failed to load games")
                return
            }
            var lines: [String] = ["CHESSCOM_GAMES|\(normalizedYm)"]
            for g in games.reversed().prefix(60) {
                let extId = (g["url"] as? String ?? "").replacingOccurrences(of: "\t", with: " ")
                let wObj = g["white"] as? [String: Any]
                let bObj = g["black"] as? [String: Any]
                let w = (wObj?["username"] as? String ?? "White").replacingOccurrences(of: "\t", with: " ")
                let b = (bObj?["username"] as? String ?? "Black").replacingOccurrences(of: "\t", with: " ")
                let wRes = wObj?["result"] as? String ?? ""
                let bRes = bObj?["result"] as? String ?? ""
                let res = wRes == "win" ? "1-0" : (bRes == "win" ? "0-1" : "1/2-1/2")
                let tc = (g["time_class"] as? String ?? "rapid").replacingOccurrences(of: "\t", with: " ")
                let endTime = g["end_time"] as? Int ?? 0
                let pgn = (g["pgn"] as? String ?? "").replacingOccurrences(of: "\r", with: " ").replacingOccurrences(of: "\n", with: " ").replacingOccurrences(of: "\t", with: " ")
                lines.append("\(extId)\t\(w)\t\(b)\t\(res)\t\(tc)\t\(endTime)\t\(pgn)")
            }
            onResult("CHESSCOM|\(lines.joined(separator: "\n"))")
        }.resume()
    }
}
