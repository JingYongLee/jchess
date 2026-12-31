package io.github.jingyonglee.jchess

import android.content.Context
import android.content.Intent
import android.net.Uri
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.nio.charset.StandardCharsets
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.Base64
import org.json.JSONObject

/**
 * Per-user OAuth 2.0 PKCE (RFC 7636 S256) helper for opt-in Lichess Masters Explorer access.
 * Uses reverse-domain redirect URI (`io.github.jingyonglee.jchess://oauth/lichess`) as required by Lichess.
 * No developer token is ever bundled; users authorize their own Lichess account via browser.
 */
object LichessOAuthHelper {
    const val CLIENT_ID = BuildConfig.APPLICATION_ID
    const val REDIRECT_SCHEME = BuildConfig.APPLICATION_ID
    const val REDIRECT_URI = "$REDIRECT_SCHEME://oauth/lichess"
    private const val AUTH_ENDPOINT = "https://lichess.org/oauth"
    private const val TOKEN_ENDPOINT = "https://lichess.org/api/token"

    data class PkceSession(
        val verifier: String,
        val challenge: String,
        val state: String,
    )

    fun createPkceSession(): PkceSession {
        val rng = SecureRandom()
        val verifierBytes = ByteArray(32).also { rng.nextBytes(it) }
        val stateBytes = ByteArray(16).also { rng.nextBytes(it) }
        val verifier = base64Url(verifierBytes)
        val challenge = base64Url(MessageDigest.getInstance("SHA-256").digest(verifier.toByteArray(Charsets.US_ASCII)))
        val state = base64Url(stateBytes)
        return PkceSession(verifier = verifier, challenge = challenge, state = state)
    }

    fun buildAuthorizeUri(session: PkceSession): Uri = Uri.parse(AUTH_ENDPOINT).buildUpon()
        .appendQueryParameter("response_type", "code")
        .appendQueryParameter("client_id", CLIENT_ID)
        .appendQueryParameter("redirect_uri", REDIRECT_URI)
        .appendQueryParameter("scope", "study:read")
        .appendQueryParameter("code_challenge_method", "S256")
        .appendQueryParameter("code_challenge", session.challenge)
        .appendQueryParameter("state", session.state)
        .build()

    fun launchBrowserAuth(context: Context, session: PkceSession) {
        val intent = Intent(Intent.ACTION_VIEW, buildAuthorizeUri(session))
        context.startActivity(intent)
    }

    fun parseCallbackCode(uri: Uri?, expectedState: String): String? {
        if (uri == null || uri.scheme != REDIRECT_SCHEME || uri.host != "oauth") return null
        val state = uri.getQueryParameter("state") ?: return null
        if (state != expectedState) return null
        return uri.getQueryParameter("code")
    }

    /** Exchanges the PKCE authorization code for a Lichess bearer `access_token` (call off UI thread). */
    fun exchangeCodeForToken(code: String, verifier: String): Result<String> = runCatching {
        val form = listOf(
            "grant_type" to "authorization_code",
            "code" to code,
            "code_verifier" to verifier,
            "redirect_uri" to REDIRECT_URI,
            "client_id" to CLIENT_ID,
        ).joinToString("&") { (k, v) ->
            "${URLEncoder.encode(k, "UTF-8")}=${URLEncoder.encode(v, "UTF-8")}"
        }
        val conn = (URL(TOKEN_ENDPOINT).openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"
            doOutput = true
            connectTimeout = 10_000
            readTimeout = 10_000
            setRequestProperty("Content-Type", "application/x-www-form-urlencoded")
            setRequestProperty("Accept", "application/json")
            setRequestProperty("User-Agent", "jchess-android/0.1.0")
        }
        try {
            conn.outputStream.use { it.write(form.toByteArray(StandardCharsets.UTF_8)) }
            val status = conn.responseCode
            val stream = if (status in 200..299) conn.inputStream else conn.errorStream
            val body = stream?.bufferedReader(StandardCharsets.UTF_8)?.readText().orEmpty()
            require(status in 200..299) { "Token exchange HTTP $status: $body" }
            val token = JSONObject(body).optString("access_token", "")
            require(token.isNotEmpty()) { "Missing access_token in Lichess response" }
            token
        } finally {
            conn.disconnect()
        }
    }

    /** Fetches the authenticated user's Lichess username (`GET /api/account`, call off UI thread). */
    fun fetchUsername(accessToken: String): String {
        return try {
            val conn = (URL("https://lichess.org/api/account").openConnection() as HttpURLConnection).apply {
                requestMethod = "GET"
                connectTimeout = 8_000
                readTimeout = 8_000
                setRequestProperty("Accept", "application/json")
                setRequestProperty("Authorization", "Bearer $accessToken")
                setRequestProperty("User-Agent", "jchess-android/0.1.0")
            }
            try {
                if (conn.responseCode in 200..299) {
                    val body = conn.inputStream.bufferedReader(StandardCharsets.UTF_8).readText()
                    JSONObject(body).optString("username", "").ifEmpty { "Connected" }
                } else {
                    "Connected"
                }
            } finally {
                conn.disconnect()
            }
        } catch (_: Exception) {
            "Connected"
        }
    }

    private fun base64Url(bytes: ByteArray): String =
        Base64.getUrlEncoder().withoutPadding().encodeToString(bytes)
}
