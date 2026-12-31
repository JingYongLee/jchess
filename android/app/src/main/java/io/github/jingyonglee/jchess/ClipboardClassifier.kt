package io.github.jingyonglee.jchess

import java.net.URI

/**
 * Pure, zero-network clipboard classifier matching Desktop (Python) and iOS (Swift) 1:1.
 *
 * Enforces:
 * - PGN/FEN-first guard (never triggers network fetches on full PGNs containing [Site] or [Link] URLs).
 * - Exact host allowlist (lichess.org / www / m; chess.com / www / m) + complete path validation.
 * - Reserved Lichess route blocklist and 12-char player secret truncation to 8-char public game ID.
 * - ToS-safe Chess.com link classification (0 HTTP requests).
 */
sealed class ClipboardKind {
    data class RawNotation(val text: String) : ClipboardKind()
    data class LichessGame(val gameId8: String) : ClipboardKind()
    data class LichessStudy(val studyId8: String, val chapterId8: String) : ClipboardKind()
    data object ChessComGameLink : ClipboardKind()
    data object InvalidLink : ClipboardKind()
}

object ClipboardClassifier {
    private val ID8_RE = Regex("^[A-Za-z0-9]{8}$")
    private val ID8_OR_12_RE = Regex("^[A-Za-z0-9]{8}(?:[A-Za-z0-9]{4})?$")
    private val URL_TOKEN_RE = Regex("""https?://\S+""", RegexOption.IGNORE_CASE)
    private val PGN_HEADER_RE = Regex("""^\s*\[[A-Za-z0-9_]+\s+"""", RegexOption.MULTILINE)
    private val PGN_MOVETEXT_RE = Regex("""(?:^|\s)1\.\s*(?:O-O(?:-O)?|[KQRBN]?[a-h]?[1-8]?x?[a-h][1-8])""")
    private val FEN_RE = Regex("""^(?:[rnbqkpRNBQKP1-8]+/){7}[rnbqkpRNBQKP1-8]+\s+[wb]\s+(?:-|[KQkqA-Ha-h]+)\s+(?:-|[a-h][36])(?:\s+\d+\s+\d+)?$""")
    private val DIGITS_RE = Regex("^[0-9]+$")

    private val LICHESS_HOSTS = setOf("lichess.org", "www.lichess.org", "m.lichess.org")
    private val CHESSCOM_HOSTS = setOf("chess.com", "www.chess.com", "m.chess.com")
    private val RESERVED_ROOTS = setOf(
        "analysis", "training", "practice", "features", "insights", "streamer",
        "timeline", "password", "bookmark", "markdown", "manifest", "settings",
        "sponsors", "security", "verified", "register", "callback", "download",
        "explorer", "standing", "broadcast", "tournaments", "puzzles", "coaches",
        "studies", "account", "inbox", "forum", "teams", "swiss", "learn",
        "video", "blog", "patron", "contact", "privacy", "terms", "source",
        "donate", "mobile", "about", "login", "signup", "logout", "tv",
        "games", "player", "players", "simul", "racer", "storm", "streak",
    )

    fun classify(text: String): ClipboardKind {
        val trimmed = text.trim()
        if (trimmed.isEmpty()) return ClipboardKind.RawNotation("")
        if (PGN_HEADER_RE.containsMatchIn(trimmed) ||
            PGN_MOVETEXT_RE.containsMatchIn(trimmed) ||
            FEN_RE.matches(trimmed)
        ) {
            return ClipboardKind.RawNotation(trimmed)
        }
        val urls = URL_TOKEN_RE.findAll(trimmed).map { it.value }.toList()
        if (urls.isEmpty()) return ClipboardKind.RawNotation(trimmed)
        if (urls.size > 1) return ClipboardKind.InvalidLink

        val rawUrl = urls[0].trimEnd('.', ',', ';', ':', '!', '?', ')', '"', '\'', ']', '>')
        val uri = try {
            URI(rawUrl)
        } catch (_: Exception) {
            return ClipboardKind.InvalidLink
        }
        val host = uri.host?.lowercase() ?: return ClipboardKind.InvalidLink
        val segs = (uri.rawPath ?: "").split('/').filter { it.isNotEmpty() }

        if (host in CHESSCOM_HOSTS) {
            val norm = if (segs.size >= 4 && segs.last().lowercase() in setOf("review", "analysis")) {
                segs.dropLast(1)
            } else {
                segs
            }
            val isGame = (norm.size == 3 && norm[0].lowercase() == "game" && norm[1].lowercase() in setOf("live", "daily") && DIGITS_RE.matches(norm[2])) ||
                (norm.size == 3 && norm[0].lowercase() in setOf("live", "daily") && norm[1].lowercase() == "game" && DIGITS_RE.matches(norm[2])) ||
                (norm.size == 4 && norm[0].lowercase() == "analysis" && norm[1].lowercase() == "game" && norm[2].lowercase() in setOf("live", "daily") && DIGITS_RE.matches(norm[3]))
            return if (isGame) ClipboardKind.ChessComGameLink else ClipboardKind.InvalidLink
        }

        if (host in LICHESS_HOSTS) {
            if (segs.isEmpty()) return ClipboardKind.InvalidLink
            val first = segs[0].lowercase()
            if (first == "study") {
                if (segs.size == 2 && ID8_RE.matches(segs[1])) {
                    return ClipboardKind.LichessStudy(segs[1], "")
                }
                if (segs.size == 3 && ID8_RE.matches(segs[1]) && ID8_RE.matches(segs[2])) {
                    return ClipboardKind.LichessStudy(segs[1], segs[2])
                }
                if (segs.size == 4 && segs[1].lowercase() == "embed" && ID8_RE.matches(segs[2]) && ID8_RE.matches(segs[3])) {
                    return ClipboardKind.LichessStudy(segs[2], segs[3])
                }
                return ClipboardKind.InvalidLink
            }
            val candId = when (first) {
                "game" -> when {
                    segs.size == 2 -> segs[1]
                    segs.size == 3 && segs[2].lowercase() in setOf("white", "black") -> segs[1]
                    segs.size == 3 && segs[1].lowercase() == "export" -> {
                        val s = segs[2]
                        if (s.lowercase().endsWith(".pgn")) s.dropLast(4) else s
                    }
                    else -> return ClipboardKind.InvalidLink
                }
                "embed" -> when {
                    segs.size == 2 -> segs[1]
                    segs.size == 3 && segs[1].lowercase() == "game" -> segs[2]
                    else -> return ClipboardKind.InvalidLink
                }
                else -> {
                    if (segs.size !in 1..2) return ClipboardKind.InvalidLink
                    if (segs.size == 2 && segs[1].lowercase() !in setOf("white", "black")) return ClipboardKind.InvalidLink
                    if ('.' in segs[0] || first in RESERVED_ROOTS) return ClipboardKind.InvalidLink
                    segs[0]
                }
            }
            return if (ID8_OR_12_RE.matches(candId)) {
                ClipboardKind.LichessGame(candId.substring(0, 8))
            } else {
                ClipboardKind.InvalidLink
            }
        }
        return ClipboardKind.InvalidLink
    }

    fun isValidPgnBody(body: String): Boolean {
        val t = body.trim()
        if (t.isEmpty()) return false
        val low = t.take(64).lowercase()
        return !low.startsWith("<!doctype") && !low.startsWith("<html") && !low.startsWith("<?xml")
    }
}
