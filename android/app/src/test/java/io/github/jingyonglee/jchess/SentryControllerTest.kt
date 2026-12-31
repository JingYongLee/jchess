package io.github.jingyonglee.jchess

import io.sentry.SentryEvent
import io.sentry.protocol.User
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.nio.file.Files

class SentryControllerTest {
    @Test
    fun dsnValidationRequiresHttps() {
        assertTrue(SentryController.isValidHttpsDsn("https://abc123@o4512695.ingest.us.sentry.io/123"))
        assertFalse(SentryController.isValidHttpsDsn(""))
        assertFalse(SentryController.isValidHttpsDsn("http://abc123@127.0.0.1:9000/123"))
        assertFalse(SentryController.isValidHttpsDsn("https://abc123:pw@o1.ingest.sentry.io/123"))
        assertFalse(SentryController.isValidHttpsDsn("https://abc123@o1.ingest.sentry.io/123?x=1"))
        assertFalse(SentryController.isValidHttpsDsn("https://abc123@example.com/123"))
        assertFalse(SentryController.isValidHttpsDsn("not-a-dsn"))
    }

    @Test
    fun beforeSendDropsUnstructuredAndReconstructsAllowlistedOnly() {
        val unstructured = SentryEvent().apply {
            user = User().apply {
                id = "persistent-install-id"
                ipAddress = "203.0.113.10"
            }
            setExtra("secret_fen", "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1")
        }
        SentryController.consentActive.set(false)
        assertNull(SentryController.sanitizeEventForPrivacy(unstructured))

        SentryController.consentActive.set(true)
        try {
            // Unstructured / automatic crash without allowlisted fault_code is dropped
            assertNull(SentryController.sanitizeEventForPrivacy(unstructured))

            // Allowlisted structured event is reconstructed cleanly without user or secret extras
            val structured = SentryEvent().apply {
                user = User().apply { id = "should-be-stripped" }
                setTag("fault_code", "storage_save_failed")
                setTag("engine_id", "/data/local/secret_engine")
                setExtra("secret_fen", "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR")
                setExtra("app_version", "0.1.0")
                setExtra("move_count", 14)
                setExtra("error_code", 2)
            }
            val sanitized = SentryController.sanitizeEventForPrivacy(structured)
            assertNotNull(sanitized)
            assertNull(sanitized!!.user)
            assertNull(sanitized.getExtra("secret_fen"))
            assertTrue(sanitized.getTag("engine_id") == "none")
            assertTrue(sanitized.getTag("fault_code") == "storage_save_failed")
        } finally {
            SentryController.consentActive.set(false)
        }
    }

    @Test
    fun revocationPurgesIsolatedOfflineCacheDirectory() {
        val tmpRoot = Files.createTempDirectory("jchess_sentry_cache_test").toFile()
        try {
            val sentryDir = File(tmpRoot, "sentry_jchess").apply { mkdirs() }
            val queuedEnvelope = File(sentryDir, "offline_envelope_1.envelope").apply {
                writeText("queued-offline-event")
            }
            assertTrue(queuedEnvelope.exists())
            assertTrue(SentryController.purgeCacheDir(tmpRoot))
            assertFalse(sentryDir.exists())
            assertFalse(queuedEnvelope.exists())
        } finally {
            tmpRoot.deleteRecursively()
        }
    }

    @Test
    fun allowlistRejectsUnknownFaultCodesAndBlocksWhenInactive() {
        SentryController.consentActive.set(false)
        assertFalse(
            SentryController.emitStructuredDiagnostic(
                faultCode = "storage_save_failed",
                engineId = "stockfish",
                appVersion = "0.1.0",
                buildType = "release",
                moveCount = 10,
                errorCode = 1,
            ),
        )
        assertFalse("arbitrary_pgn" in SentryController.ALLOWED_FAULTS)
        assertFalse("/data/local/custom_engine" in SentryController.ALLOWED_ENGINES)
    }
}
