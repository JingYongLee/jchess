import Foundation

/// Pure, zero-network clipboard classifier matching Desktop (Python) and Android (Kotlin) 1:1.
enum ClipboardKind: Equatable {
    case rawNotation(String)
    case lichessGame(String)
    case lichessStudy(String, String)
    case chessComGameLink
    case invalidLink
}

enum ClipboardClassifier {
    private static let lichessHosts: Set<String> = ["lichess.org", "www.lichess.org", "m.lichess.org"]
    private static let chessComHosts: Set<String> = ["chess.com", "www.chess.com", "m.chess.com"]
    private static let reservedRoots: Set<String> = [
        "analysis", "training", "practice", "features", "insights", "streamer",
        "timeline", "password", "bookmark", "markdown", "manifest", "settings",
        "sponsors", "security", "verified", "register", "callback", "download",
        "explorer", "standing", "broadcast", "tournaments", "puzzles", "coaches",
        "studies", "account", "inbox", "forum", "teams", "swiss", "learn",
        "video", "blog", "patron", "contact", "privacy", "terms", "source",
        "donate", "mobile", "about", "login", "signup", "logout", "tv",
        "games", "player", "players", "simul", "racer", "storm", "streak",
    ]

    private static func isAlnum(_ s: String, exact: Int) -> Bool {
        s.count == exact && s.unicodeScalars.allSatisfy { CharacterSet.alphanumerics.contains($0) && $0.isASCII }
    }

    private static func isAlnum8Or12(_ s: String) -> Bool {
        (s.count == 8 || s.count == 12) && s.unicodeScalars.allSatisfy { CharacterSet.alphanumerics.contains($0) && $0.isASCII }
    }

    private static func isDigits(_ s: String) -> Bool {
        !s.isEmpty && s.unicodeScalars.allSatisfy { $0.value >= 48 && $0.value <= 57 }
    }

    private static func matchesRegex(_ pattern: String, in text: String, options: NSRegularExpression.Options = []) -> Bool {
        guard let re = try? NSRegularExpression(pattern: pattern, options: options) else { return false }
        let range = NSRange(text.startIndex..<text.endIndex, in: text)
        return re.firstMatch(in: text, options: [], range: range) != nil
    }

    static func classify(_ text: String) -> ClipboardKind {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmed.isEmpty { return .rawNotation("") }
        if matchesRegex(#"^\s*\[[A-Za-z0-9_]+\s+""#, in: trimmed, options: [.anchorsMatchLines])
            || matchesRegex(#"(?:^|\s)1\.\s*(?:O-O(?:-O)?|[KQRBN]?[a-h]?[1-8]?x?[a-h][1-8])"#, in: trimmed)
            || matchesRegex(#"^(?:[rnbqkpRNBQKP1-8]+/){7}[rnbqkpRNBQKP1-8]+\s+[wb]\s+(?:-|[KQkqA-Ha-h]+)\s+(?:-|[a-h][36])(?:\s+\d+\s+\d+)?$"#, in: trimmed)
        {
            return .rawNotation(trimmed)
        }
        guard let urlRe = try? NSRegularExpression(pattern: #"https?://\S+"#, options: [.caseInsensitive]) else {
            return .rawNotation(trimmed)
        }
        let range = NSRange(trimmed.startIndex..<trimmed.endIndex, in: trimmed)
        let matches = urlRe.matches(in: trimmed, options: [], range: range)
        if matches.isEmpty { return .rawNotation(trimmed) }
        if matches.count > 1 { return .invalidLink }
        guard let r = Range(matches[0].range, in: trimmed) else { return .invalidLink }
        let punct = CharacterSet(charactersIn: ".,;:!?)\"']>")
        let rawUrl = String(trimmed[r]).trimmingCharacters(in: punct)
        guard let comps = URLComponents(string: rawUrl), let host = comps.host?.lowercased() else {
            return .invalidLink
        }
        let segs = comps.path.split(separator: "/").map(String.init).filter { !$0.isEmpty }

        if chessComHosts.contains(host) {
            var norm = segs
            if norm.count >= 4 && ["review", "analysis"].contains(norm.last?.lowercased() ?? "") {
                norm.removeLast()
            }
            let isGame = (norm.count == 3 && norm[0].lowercased() == "game" && ["live", "daily"].contains(norm[1].lowercased()) && isDigits(norm[2]))
                || (norm.count == 3 && ["live", "daily"].contains(norm[0].lowercased()) && norm[1].lowercased() == "game" && isDigits(norm[2]))
                || (norm.count == 4 && norm[0].lowercased() == "analysis" && norm[1].lowercased() == "game" && ["live", "daily"].contains(norm[2].lowercased()) && isDigits(norm[3]))
            return isGame ? .chessComGameLink : .invalidLink
        }

        if lichessHosts.contains(host) {
            guard !segs.isEmpty else { return .invalidLink }
            let first = segs[0].lowercased()
            if first == "study" {
                if segs.count == 2 && isAlnum(segs[1], exact: 8) {
                    return .lichessStudy(segs[1], "")
                }
                if segs.count == 3 && isAlnum(segs[1], exact: 8) && isAlnum(segs[2], exact: 8) {
                    return .lichessStudy(segs[1], segs[2])
                }
                if segs.count == 4 && segs[1].lowercased() == "embed" && isAlnum(segs[2], exact: 8) && isAlnum(segs[3], exact: 8) {
                    return .lichessStudy(segs[2], segs[3])
                }
                return .invalidLink
            }
            let candId: String
            if first == "game" {
                if segs.count == 2 {
                    candId = segs[1]
                } else if segs.count == 3 && ["white", "black"].contains(segs[2].lowercased()) {
                    candId = segs[1]
                } else if segs.count == 3 && segs[1].lowercased() == "export" {
                    let s = segs[2]
                    candId = s.lowercased().hasSuffix(".pgn") ? String(s.dropLast(4)) : s
                } else {
                    return .invalidLink
                }
            } else if first == "embed" {
                if segs.count == 2 {
                    candId = segs[1]
                } else if segs.count == 3 && segs[1].lowercased() == "game" {
                    candId = segs[2]
                } else {
                    return .invalidLink
                }
            } else {
                guard segs.count == 1 || segs.count == 2 else { return .invalidLink }
                if segs.count == 2 && !["white", "black"].contains(segs[1].lowercased()) { return .invalidLink }
                if segs[0].contains(".") || reservedRoots.contains(first) { return .invalidLink }
                candId = segs[0]
            }
            if isAlnum8Or12(candId) {
                return .lichessGame(String(candId.prefix(8)))
            }
            return .invalidLink
        }
        return .invalidLink
    }

    static func isValidPgnBody(_ body: String) -> Bool {
        let t = body.trimmingCharacters(in: .whitespacesAndNewlines)
        if t.isEmpty { return false }
        let low = t.prefix(64).lowercased()
        return !low.hasPrefix("<!doctype") && !low.hasPrefix("<html") && !low.hasPrefix("<?xml")
    }
}
