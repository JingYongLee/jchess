package io.github.jingyonglee.jchess

import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.nio.charset.StandardCharsets
import java.security.MessageDigest
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone
import java.util.concurrent.Executors
import java.util.concurrent.Future

/**
 * On-demand, read-only Chess.com PubAPI client for Android.
 *
 * - Runs requests 1-at-a-time on a dedicated single-thread executor (canceling superseded calls).
 * - Sends a recognizable contact-bearing User-Agent header.
 * - Uses conditional ETag / Last-Modified caching under [cacheRoot]/chesscom.
 * - Handles 404, 410, 429, and network errors cleanly without throwing.
 */
class ChessComPubApiClient(private val cacheRoot: File) {
    private val executor = Executors.newSingleThreadExecutor()
    private val lock = Any()
    private var activeTask: Future<*>? = null

    fun fetchArchivesAsync(rawUsername: String, onResult: (String) -> Unit) {
        submit {
            onResult(fetchArchivesSync(rawUsername))
        }
    }

    fun fetchMonthGamesAsync(rawUsername: String, yearMonth: String, onResult: (String) -> Unit) {
        submit {
            onResult(fetchMonthGamesSync(rawUsername, yearMonth))
        }
    }

    fun shutdown() {
        synchronized(lock) {
            activeTask?.cancel(true)
            activeTask = null
        }
        executor.shutdownNow()
    }

    private fun submit(block: () -> Unit) {
        synchronized(lock) {
            activeTask?.cancel(true)
            activeTask = executor.submit {
                if (!Thread.currentThread().isInterrupted) {
                    block()
                }
            }
        }
    }

    private fun fetchArchivesSync(rawUsername: String): String {
        val username = normalizeUsername(rawUsername)
            ?: return "CHESSCOM_ERR|404|Enter a valid public Chess.com username."
        val qUser = URLEncoder.encode(username, "UTF-8")
        val (pCode, pJson) = getJson("https://api.chess.com/pub/player/$qUser")
        if (pCode != 200 || pJson == null) return errorPayload(pCode)
        val canonical = pJson.optString("username", username).trim().ifEmpty { username }

        val (aCode, aJson) = getJson("https://api.chess.com/pub/player/$qUser/games/archives")
        if (aCode != 200 || aJson == null) return errorPayload(aCode)
        return formatArchivesPayload(canonical, aJson)
    }

    private fun fetchMonthGamesSync(rawUsername: String, yearMonth: String): String {
        val username = normalizeUsername(rawUsername)
            ?: return "CHESSCOM_ERR|404|Invalid Chess.com username."
        val ym = yearMonth.trim()
        if (!YEAR_MONTH_REGEX.matches(ym)) {
            return "CHESSCOM_ERR|404|Invalid Chess.com archive month."
        }
        val qUser = URLEncoder.encode(username, "UTF-8")
        val (code, json) = getJson("https://api.chess.com/pub/player/$qUser/games/$ym")
        if (code != 200 || json == null) return errorPayload(code)
        return formatMonthGamesPayload(ym, json)
    }

    private fun getJson(urlStr: String): Pair<Int, JSONObject?> {
        val cdir = File(cacheRoot, "chesscom").apply { mkdirs() }
        val key = sha256Prefix(urlStr)
        val metaFile = File(cdir, "$key.meta.json")
        val bodyFile = File(cdir, "$key.json")

        var etag = ""
        var lastModified = ""
        if (metaFile.exists() && bodyFile.exists()) {
            try {
                val meta = JSONObject(metaFile.readText(StandardCharsets.UTF_8))
                etag = meta.optString("etag", "")
                lastModified = meta.optString("last_modified", "")
            } catch (_: Exception) {
                // Ignore corrupt cache metadata
            }
        }

        var conn: HttpURLConnection? = null
        return try {
            conn = (URL(urlStr).openConnection() as HttpURLConnection).apply {
                requestMethod = "GET"
                connectTimeout = 10_000
                readTimeout = 15_000
                setRequestProperty("User-Agent", USER_AGENT)
                setRequestProperty("Accept", "application/json")
                if (etag.isNotEmpty()) setRequestProperty("If-None-Match", etag)
                if (lastModified.isNotEmpty()) setRequestProperty("If-Modified-Since", lastModified)
            }
            val code = conn.responseCode
            when (code) {
                200 -> {
                    val body = conn.inputStream.bufferedReader(StandardCharsets.UTF_8).use { it.readText() }
                    val obj = JSONObject(body)
                    try {
                        bodyFile.writeText(body, StandardCharsets.UTF_8)
                        val newMeta = JSONObject()
                        conn.getHeaderField("ETag")?.let { newMeta.put("etag", it) }
                        conn.getHeaderField("Last-Modified")?.let { newMeta.put("last_modified", it) }
                        metaFile.writeText(newMeta.toString(), StandardCharsets.UTF_8)
                    } catch (_: Exception) {
                        // Cache write failure is non-fatal
                    }
                    Pair(200, obj)
                }
                304 -> {
                    if (bodyFile.exists()) {
                        val cached = JSONObject(bodyFile.readText(StandardCharsets.UTF_8))
                        Pair(200, cached)
                    } else {
                        Pair(0, null)
                    }
                }
                else -> Pair(code, null)
            }
        } catch (_: Exception) {
            Pair(0, null)
        } finally {
            conn?.disconnect()
        }
    }

    companion object {
        const val USER_AGENT = "JChess/0.1.0 (+https://github.com/JingYongLee/jchess)"
        private val USERNAME_REGEX = Regex("^[a-z0-9_-]{3,32}$")
        private val YEAR_MONTH_REGEX = Regex("^\\d{4}/\\d{2}$")
        private val DRAW_RESULTS = setOf(
            "agreed",
            "repetition",
            "stalemate",
            "insufficient",
            "50move",
            "timevsinsufficient"
        )

        fun normalizeUsername(raw: String): String? {
            val cleaned = raw.trim().removePrefix("@").lowercase(Locale.US)
            return if (USERNAME_REGEX.matches(cleaned)) cleaned else null
        }

        fun errorPayload(code: Int): String = when (code) {
            404 -> "CHESSCOM_ERR|404|Player not found on Chess.com."
            410 -> "CHESSCOM_ERR|410|This Chess.com account is unavailable."
            429 -> "CHESSCOM_ERR|429|Chess.com rate limit reached. Please wait a moment."
            else -> "CHESSCOM_ERR|NET|Could not reach Chess.com. Check your connection."
        }

        fun formatArchivesPayload(canonical: String, archivesJson: JSONObject): String {
            val arr = archivesJson.optJSONArray("archives")
            val months = mutableListOf<String>()
            if (arr != null) {
                for (i in arr.length() - 1 downTo 0) {
                    val s = arr.optString(i, "").trimEnd('/')
                    val parts = s.split("/")
                    if (parts.size >= 2) {
                        val y = parts[parts.size - 2]
                        val m = parts[parts.size - 1]
                        if (y.length == 4 && y.all { it.isDigit() } && m.length == 2 && m.all { it.isDigit() }) {
                            months.add("$y/$m")
                            if (months.size >= 24) break
                        }
                    }
                }
            }
            return "CHESSCOM_ARCHIVES|$canonical|${months.joinToString(",")}"
        }

        fun formatMonthGamesPayload(yearMonth: String, monthJson: JSONObject): String {
            val arr = monthJson.optJSONArray("games")
            val games = mutableListOf<JSONObject>()
            if (arr != null) {
                for (i in 0 until arr.length()) {
                    val g = arr.optJSONObject(i) ?: continue
                    games.add(g)
                }
            }
            games.sortByDescending { it.optLong("end_time", 0L) }
            val sb = StringBuilder()
            sb.append("CHESSCOM_GAMES|").append(yearMonth)
            val fmt = SimpleDateFormat("yyyy-MM-dd", Locale.US).apply {
                timeZone = TimeZone.getTimeZone("UTC")
            }
            var emitted = 0
            for (g in games) {
                if (emitted >= 40) break
                val pgn = g.optString("pgn", "").trim()
                val rules = g.optString("rules", "chess").trim().ifEmpty { "chess" }
                if (pgn.isEmpty() && rules == "chess") continue
                val extId = g.optString("url", "").ifEmpty { g.optString("uuid", "") }.trim()
                val white = g.optJSONObject("white")
                val black = g.optJSONObject("black")
                val wName = white?.optString("username", "White") ?: "White"
                val bName = black?.optString("username", "Black") ?: "Black"
                val wElo = white?.optInt("rating", 0)?.let { if (it > 0) it.toString() else "" } ?: ""
                val bElo = black?.optInt("rating", 0)?.let { if (it > 0) it.toString() else "" } ?: ""
                val wRes = white?.optString("result", "") ?: ""
                val bRes = black?.optString("result", "") ?: ""
                val res = when {
                    wRes == "win" -> "1-0"
                    bRes == "win" -> "0-1"
                    wRes in DRAW_RESULTS || bRes in DRAW_RESULTS -> "1/2-1/2"
                    else -> "*"
                }
                val tc = g.optString("time_class", "").trim()
                val endTs = g.optLong("end_time", 0L)
                val endDate = if (endTs > 0L) fmt.format(Date(endTs * 1000L)) else yearMonth.replace("/", "-")
                val escPgn = pgn.replace("\r", "").replace("\t", " ").replace("\n", "\\n")
                sb.append('\n')
                    .append(cleanField(extId)).append('\t')
                    .append(cleanField(wName)).append('\t')
                    .append(cleanField(wElo)).append('\t')
                    .append(cleanField(bName)).append('\t')
                    .append(cleanField(bElo)).append('\t')
                    .append(cleanField(res)).append('\t')
                    .append(cleanField(tc)).append('\t')
                    .append(cleanField(rules)).append('\t')
                    .append(cleanField(endDate)).append('\t')
                    .append(escPgn)
                emitted++
            }
            return sb.toString()
        }

        private fun cleanField(s: String): String =
            s.replace("\t", " ").replace("\n", " ").replace("\r", "")

        private fun sha256Prefix(input: String): String {
            val md = MessageDigest.getInstance("SHA-256")
            val bytes = md.digest(input.toByteArray(StandardCharsets.UTF_8))
            val sb = StringBuilder(24)
            for (i in 0 until 12) {
                sb.append(String.format(Locale.US, "%02x", bytes[i].toInt() and 0xff))
            }
            return sb.toString()
        }
    }
}
