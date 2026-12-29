package io.github.jingyonglee.jchess

import java.security.MessageDigest
import java.util.Base64
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class JchessUnitTests {
    @Test
    fun lichessPkceSessionProducesValidRfc7636S256Challenge() {
        val s1 = LichessOAuthHelper.createPkceSession()
        val s2 = LichessOAuthHelper.createPkceSession()

        assertNotEquals("PKCE verifier must be random", s1.verifier, s2.verifier)
        assertNotEquals("OAuth state must be random", s1.state, s2.state)
        assertTrue("Verifier length >= 43", s1.verifier.length >= 43)
        assertTrue("Challenge must be URL-safe without padding", !s1.challenge.contains("="))

        val expectedChallenge = Base64.getUrlEncoder().withoutPadding().encodeToString(
            MessageDigest.getInstance("SHA-256").digest(s1.verifier.toByteArray(Charsets.US_ASCII)),
        )
        assertEquals(expectedChallenge, s1.challenge)
        assertEquals("io.github.jingyonglee.jchess://oauth/lichess", LichessOAuthHelper.REDIRECT_URI)
    }

    @Test
    fun engineProcessHostAcceptsEmptyEngineMapSafely() {
        val host = EngineProcessHost(emptyMap())
        host.stop()
    }
}
