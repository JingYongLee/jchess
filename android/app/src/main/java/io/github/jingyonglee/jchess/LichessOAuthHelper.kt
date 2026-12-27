package io.github.jingyonglee.jchess

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.util.Base64
import java.security.MessageDigest
import java.security.SecureRandom

/**
 * Per-user OAuth 2.0 PKCE (RFC 7636 S256) helper for opt-in Lichess Masters Explorer access.
 * No developer token is ever bundled; users authorize their own Lichess account via browser.
 */
object LichessOAuthHelper {
    const val CLIENT_ID = "jchess-android"
    const val REDIRECT_URI = "jchess://oauth/lichess"
    private const val AUTH_ENDPOINT = "https://lichess.org/oauth"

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
        .appendQueryParameter("code_challenge_method", "S256")
        .appendQueryParameter("code_challenge", session.challenge)
        .appendQueryParameter("state", session.state)
        .build()

    fun launchBrowserAuth(context: Context, session: PkceSession) {
        val intent = Intent(Intent.ACTION_VIEW, buildAuthorizeUri(session))
        context.startActivity(intent)
    }

    fun parseCallbackCode(uri: Uri?, expectedState: String): String? {
        if (uri == null || uri.scheme != "jchess" || uri.host != "oauth") return null
        val state = uri.getQueryParameter("state") ?: return null
        if (state != expectedState) return null
        return uri.getQueryParameter("code")
    }

    private fun base64Url(bytes: ByteArray): String =
        Base64.encodeToString(bytes, Base64.URL_SAFE or Base64.NO_PADDING or Base64.NO_WRAP)
}
