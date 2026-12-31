package io.github.jingyonglee.jchess

import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.InputStream
import java.io.OutputStream
import java.io.PipedInputStream
import java.io.PipedOutputStream
import java.nio.charset.StandardCharsets
import java.security.MessageDigest
import java.util.Base64
import java.util.concurrent.ConcurrentLinkedQueue
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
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

    @Test
    fun chessComUsernameNormalizationAndErrorPayloads() {
        assertEquals("hikaru", ChessComPubApiClient.normalizeUsername("  @Hikaru "))
        assertEquals("magnus_carlsen-1", ChessComPubApiClient.normalizeUsername("Magnus_Carlsen-1"))
        assertNull(ChessComPubApiClient.normalizeUsername("ab"))
        assertNull(ChessComPubApiClient.normalizeUsername("bad user!"))
        assertTrue(ChessComPubApiClient.USER_AGENT.contains("github.com/JingYongLee/jchess"))
        assertTrue(ChessComPubApiClient.errorPayload(404).startsWith("CHESSCOM_ERR|404|"))
        assertTrue(ChessComPubApiClient.errorPayload(410).startsWith("CHESSCOM_ERR|410|"))
        assertTrue(ChessComPubApiClient.errorPayload(429).startsWith("CHESSCOM_ERR|429|"))
        assertTrue(ChessComPubApiClient.errorPayload(503).startsWith("CHESSCOM_ERR|NET|"))
    }

    private class FakeProcess(
        private val stdoutData: String = "",
        private val stderrData: String = "",
        private val exitCode: Int = 0,
        private val exitLatch: CountDownLatch = CountDownLatch(0),
    ) : Process() {
        val stdinCapture = ByteArrayOutputStream()
        private val outPipeIn = PipedInputStream(16384)
        private val outPipeOut = PipedOutputStream(outPipeIn)
        private val errStream = ByteArrayInputStream(stderrData.toByteArray(StandardCharsets.UTF_8))

        init {
            if (stdoutData.isNotEmpty()) {
                outPipeOut.write(stdoutData.toByteArray(StandardCharsets.UTF_8))
                outPipeOut.flush()
            }
        }

        fun closeStdout() {
            try { outPipeOut.close() } catch (_: Exception) {}
        }

        override fun getOutputStream(): OutputStream = stdinCapture
        override fun getInputStream(): InputStream = outPipeIn
        override fun getErrorStream(): InputStream = errStream
        override fun waitFor(): Int {
            exitLatch.await(5, TimeUnit.SECONDS)
            closeStdout()
            return exitCode
        }
        override fun exitValue(): Int = exitCode
        override fun destroy() {
            exitLatch.countDown()
            closeStdout()
        }
    }

    @Test
    fun androidEngineSupervisorEpochsPreventStaleReaderClobberAndEmitStartedAck() {
        val lifecycleEvents = ConcurrentLinkedQueue<Triple<Long, Int, String>>()
        val outboundCmds = ConcurrentLinkedQueue<ByteArray>()
        val startedEpochs = ConcurrentLinkedQueue<Long>()
        val startedLatch2 = CountDownLatch(2)
        val switchLatch = CountDownLatch(3)

        val bridge = object : EngineHostBridge {
            override fun feedEpochLine(epoch: Long, line: ByteArray): Boolean = true
            override fun feedLifecycle(epoch: Long, kind: Int, code: Int, detail: ByteArray): Boolean {
                val txt = String(detail, StandardCharsets.UTF_8)
                lifecycleEvents.add(Triple(epoch, kind, txt))
                if (kind == EngineProcessHost.EVENT_STARTED) {
                    startedEpochs.add(epoch)
                    startedLatch2.countDown()
                    switchLatch.countDown()
                }
                return true
            }
            override fun popCmd(): ByteArray? = outboundCmds.poll()
            override fun popHostEffect(): ByteArray? = null
        }

        val spawnCount = AtomicInteger(0)
        val firstProcExit = CountDownLatch(1)
        val secondProcExit = CountDownLatch(1)
        val thirdProcExit = CountDownLatch(1)
        val host = EngineProcessHost(
            enginePaths = mapOf("stockfish" to "/fake/sf", "patricia" to "/fake/pat"),
            initialEngineId = "stockfish",
            bridge = bridge,
            backoffScheduleMs = longArrayOf(30L, 60L, 120L),
            processFactory = { path ->
                val n = spawnCount.incrementAndGet()
                when (n) {
                    1 -> FakeProcess(stderrData = "boom", exitCode = 1, exitLatch = firstProcExit)
                    2 -> FakeProcess(exitCode = 0, exitLatch = secondProcExit)
                    else -> FakeProcess(exitCode = 0, exitLatch = thirdProcExit)
                }
            },
        )
        try {
            host.start()
            // Crash epoch 1 -> supervisor emits EXITED(1) and delayed-respawns epoch 2
            firstProcExit.countDown()
            assertTrue("Expected initial + delayed respawn STARTED", startedLatch2.await(3, TimeUnit.SECONDS))
            val ep2 = host.currentEpoch()
            assertEquals(2L, ep2)

            // Switch to patricia -> epoch 3; even if epoch 2 exits late, it must NOT clobber epoch 3
            host.requestSwitch("patricia")
            assertTrue("Expected switch STARTED epoch 3", switchLatch.await(3, TimeUnit.SECONDS))
            val ep3 = host.currentEpoch()
            assertEquals(3L, ep3)
            secondProcExit.countDown()
            Thread.sleep(80L)
            assertEquals("Stale reader exit from epoch 2 must not clobber epoch 3", 3L, host.currentEpoch())
            assertTrue(
                "No EXITED event should be emitted for epoch 3",
                lifecycleEvents.none { it.first == 3L && it.second == EngineProcessHost.EVENT_EXITED },
            )
        } finally {
            thirdProcExit.countDown()
            host.stop()
        }
    }

    @Test
    fun hostEffectDispatcherRemainsFunctionalWithoutAnyEngine() {
        val effects = ConcurrentLinkedQueue<ByteArray>()
        effects.add("OAUTH".toByteArray(StandardCharsets.UTF_8))
        effects.add("BLE_CMD:SCAN".toByteArray(StandardCharsets.UTF_8))
        effects.add("COPY:rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1".toByteArray(StandardCharsets.UTF_8))

        val received = ConcurrentLinkedQueue<String>()
        val latch = CountDownLatch(3)
        val bridge = object : EngineHostBridge {
            override fun feedEpochLine(epoch: Long, line: ByteArray): Boolean = true
            override fun feedLifecycle(epoch: Long, kind: Int, code: Int, detail: ByteArray): Boolean = true
            override fun popCmd(): ByteArray? = null
            override fun popHostEffect(): ByteArray? = effects.poll()
        }

        val dispatcher = HostEffectDispatcher(bridge = bridge) { req ->
            received.add(req)
            latch.countDown()
        }
        try {
            dispatcher.start()
            assertTrue("All 3 host effects must dispatch with no engine present", latch.await(3, TimeUnit.SECONDS))
            assertEquals(listOf("OAUTH", "BLE_CMD:SCAN", "COPY:rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"), received.toList())
        } finally {
            dispatcher.stop()
        }
    }

    @Test
    fun engineStdoutCoalescesInfoBurstsAndWakesImmediatelyOnBestmove() {
        val wakes = AtomicInteger(0)
        val bestmoveLatch = CountDownLatch(1)
        val lines = buildString {
            for (d in 1..40) {
                append("info depth ").append(d).append(" score cp ").append(d * 2).append(" pv e2e4 e7e5\n")
            }
            append("bestmove e2e4\n")
        }
        val bridge = object : EngineHostBridge {
            override fun feedEpochLine(epoch: Long, line: ByteArray): Boolean {
                if (String(line, StandardCharsets.UTF_8).startsWith("bestmove ")) {
                    bestmoveLatch.countDown()
                }
                return true
            }
            override fun feedLifecycle(epoch: Long, kind: Int, code: Int, detail: ByteArray): Boolean = true
            override fun popCmd(): ByteArray? = null
            override fun popHostEffect(): ByteArray? = null
        }
        val exitLatch = CountDownLatch(1)
        val host = EngineProcessHost(
            enginePaths = mapOf("stockfish" to "/fake/sf"),
            initialEngineId = "stockfish",
            bridge = bridge,
            onLifecycleWake = { wakes.incrementAndGet() },
            processFactory = { FakeProcess(stdoutData = lines, exitCode = 0, exitLatch = exitLatch) },
        )
        try {
            host.start()
            assertTrue("Expected bestmove to be delivered", bestmoveLatch.await(3, TimeUnit.SECONDS))
            Thread.sleep(40L)
            // Started + at most 1-2 coalesced info wakes + immediate bestmove wake (never 40+ wakes!)
            assertTrue("Expected coalesced wakes <= 10, got ${wakes.get()}", wakes.get() in 2..10)
        } finally {
            exitLatch.countDown()
            host.stop()
        }
    }
}
