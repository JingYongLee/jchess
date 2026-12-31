package io.github.jingyonglee.jchess

import android.util.Log
import java.io.BufferedReader
import java.io.BufferedWriter
import java.io.File
import java.io.IOException
import java.io.InputStreamReader
import java.io.OutputStreamWriter
import java.nio.charset.StandardCharsets
import java.util.concurrent.Executors
import java.util.concurrent.ScheduledExecutorService
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicLong

/**
 * Abstract bridge used by [EngineProcessHost] and [HostEffectDispatcher] so unit tests
 * can exercise process epochs, delayed respawns, and IPC isolation without loading `libjchess.so`.
 */
interface EngineHostBridge {
    fun feedEpochLine(epoch: Long, line: ByteArray): Boolean
    fun feedLifecycle(epoch: Long, kind: Int, code: Int, detail: ByteArray): Boolean
    fun popCmd(): ByteArray?
    fun popHostEffect(): ByteArray?
    fun supportsBlockingWait(): Boolean = false
    fun popCmdWait(timeoutMs: Int): ByteArray? = popCmd()
    fun popHostEffectWait(timeoutMs: Int): ByteArray? = popHostEffect()
    fun wakeWaiters() {}
}

object JniEngineHostBridge : EngineHostBridge {
    override fun feedEpochLine(epoch: Long, line: ByteArray): Boolean =
        EngineProcessHost.nativeFeedEpochLine(epoch, line)

    override fun feedLifecycle(epoch: Long, kind: Int, code: Int, detail: ByteArray): Boolean =
        EngineProcessHost.nativeFeedLifecycle(epoch, kind, code, detail)

    override fun popCmd(): ByteArray? = EngineProcessHost.nativePopCmd()
    override fun popHostEffect(): ByteArray? = EngineProcessHost.nativePopClipReq()
    override fun supportsBlockingWait(): Boolean = true
    override fun popCmdWait(timeoutMs: Int): ByteArray? = EngineProcessHost.nativePopCmdWait(timeoutMs)
    override fun popHostEffectWait(timeoutMs: Int): ByteArray? = EngineProcessHost.nativePopClipReqWait(timeoutMs)
    override fun wakeWaiters() = EngineProcessHost.nativeWakeWaiters()
}

/**
 * Owner 1: Always-on Host Effect Dispatcher.
 *
 * Runs with the Activity regardless of whether any UCI engine binary is present or alive,
 * and never blocks on engine stdin pipes. Services clipboard, OAuth, BLE, downloads, and SFX.
 */
class HostEffectDispatcher(
    private val bridge: EngineHostBridge = JniEngineHostBridge,
    private val onHostEffect: (String) -> Unit,
) {
    private val running = AtomicBoolean(false)
    private var worker: Thread? = null

    fun start() {
        if (!running.compareAndSet(false, true)) return
        worker = Thread({
            try {
                while (running.get()) {
                    val reqBytes = if (bridge.supportsBlockingWait()) {
                        bridge.popHostEffectWait(250)
                    } else {
                        bridge.popHostEffect()
                    }
                    if (reqBytes != null && reqBytes.isNotEmpty()) {
                        onHostEffect(String(reqBytes, StandardCharsets.UTF_8))
                    } else if (!bridge.supportsBlockingWait()) {
                        Thread.sleep(10L)
                    }
                }
            } catch (_: InterruptedException) {
                Thread.currentThread().interrupt()
            } catch (t: Throwable) {
                Log.e("jchess_ipc", "host effect dispatcher error", t)
            }
        }, "jchess-host-effects").apply {
            isDaemon = true
            start()
        }
    }

    fun stop() {
        if (!running.compareAndSet(true, false)) return
        bridge.wakeWaiters()
        worker?.interrupt()
        worker = null
    }
}

/**
 * Owner 2 & 3: Serialized Engine Supervisor + Per-Incarnation Engine I/O Workers.
 *
 * - Owns a monotonic process [activeEpoch] and emits explicit `EngineStarted(epoch)` on the
 *   dedicated typed JNI lifecycle channel before Blood sends `uci`.
 * - Separates stdout and stderr (`redirectErrorStream(false)`) with a bounded 16 KiB stderr ring.
 * - Workers never spawn replacements directly; they report termination/write failures to the
 *   single-threaded supervisor, which ignores stale epochs from superseded incarnations.
 * - Keeps all blocking spawn/shutdown/backoff work off the Android UI thread.
 */
class EngineProcessHost(
    private val enginePaths: Map<String, String>,
    private val initialEngineId: String = "stockfish",
    private val bridge: EngineHostBridge = JniEngineHostBridge,
    private val onLifecycleWake: (() -> Unit)? = null,
    private val processFactory: ((String) -> Process)? = null,
    private val backoffScheduleMs: LongArray = longArrayOf(250L, 750L, 2000L),
) {
    private val running = AtomicBoolean(false)
    private val epochSeq = AtomicLong(0L)
    private val activeEpoch = AtomicLong(0L)

    @Volatile private var activeProcess: Process? = null
    @Volatile private var activeWriter: BufferedWriter? = null
    @Volatile private var activeEngineId: String = initialEngineId
    private var activeStdoutThread: Thread? = null
    private var activeStderrThread: Thread? = null
    private var activeExitThread: Thread? = null

    private var supervisor: ScheduledExecutorService? = null
    private var stdinThread: Thread? = null

    private val restartTimestampsMs = ArrayDeque<Long>()
    private var currentStartMs: Long = 0L

    fun currentEpoch(): Long = activeEpoch.get()

    fun start() {
        if (!running.compareAndSet(false, true)) return
        val sup = Executors.newSingleThreadScheduledExecutor { r ->
            Thread(r, "jchess-engine-supervisor").apply { isDaemon = true }
        }
        supervisor = sup
        sup.execute { spawnEngineLocked(initialEngineId, isRespawn = false) }
        // Low-power 1 Hz heartbeat while an engine process is alive so Blood's watchdog
        // still fires on a silently hung engine without 120 Hz Choreographer pinning.
        sup.scheduleWithFixedDelay({
            if (running.get() && activeProcess != null) {
                onLifecycleWake?.invoke()
            }
        }, 1000L, 1000L, TimeUnit.MILLISECONDS)
        stdinThread = Thread({
            try {
                while (running.get()) {
                    val cmdBytes = if (bridge.supportsBlockingWait()) {
                        bridge.popCmdWait(250)
                    } else {
                        bridge.popCmd()
                    }
                    if (cmdBytes != null && cmdBytes.isNotEmpty()) {
                        handleOutboundCmd(String(cmdBytes, StandardCharsets.UTF_8))
                    } else if (!bridge.supportsBlockingWait()) {
                        Thread.sleep(8L)
                    }
                }
            } catch (_: InterruptedException) {
                Thread.currentThread().interrupt()
            } catch (t: Throwable) {
                Log.e("jchess_uci", "stdin dispatcher error", t)
            }
        }, "jchess-uci-stdin").apply {
            isDaemon = true
            start()
        }
    }

    fun requestSwitch(engineId: String) {
        supervisor?.execute {
            if (running.get()) {
                restartTimestampsMs.clear()
                spawnEngineLocked(engineId, isRespawn = false)
            }
        }
    }

    fun requestRestart(engineId: String = activeEngineId) {
        supervisor?.execute {
            if (running.get()) {
                restartTimestampsMs.clear()
                spawnEngineLocked(engineId, isRespawn = false)
            }
        }
    }

    private fun handleOutboundCmd(raw: String) {
        if (raw.startsWith("__SWITCH__:")) {
            val nextId = raw.removePrefix("__SWITCH__:").trim()
            if (nextId.isNotEmpty()) {
                requestSwitch(nextId)
            }
            return
        }
        if (raw.startsWith("__RESTART__:")) {
            val nextId = raw.removePrefix("__RESTART__:").trim().ifEmpty { activeEngineId }
            requestRestart(nextId)
            return
        }
        val pipe = raw.indexOf('|')
        val targetEpoch: Long
        val cmd: String
        if (pipe > 0) {
            targetEpoch = raw.substring(0, pipe).toLongOrNull() ?: 0L
            cmd = raw.substring(pipe + 1)
        } else {
            targetEpoch = activeEpoch.get()
            cmd = raw
        }
        val liveEpoch = activeEpoch.get()
        if (targetEpoch <= 0L || targetEpoch != liveEpoch) {
            return
        }
        val bw = activeWriter ?: return
        try {
            bw.write(cmd)
            bw.newLine()
            bw.flush()
        } catch (ioe: IOException) {
            activeWriter = null
            val msg = ioe.message ?: "stdin broken pipe"
            supervisor?.execute { onWriteFailedLocked(liveEpoch, activeEngineId, msg) }
        }
    }

    private fun emitLifecycle(epoch: Long, kind: Int, code: Int, detail: String) {
        bridge.feedLifecycle(epoch, kind, code, detail.toByteArray(StandardCharsets.UTF_8))
        onLifecycleWake?.invoke()
    }

    private fun spawnEngineLocked(engineId: String, isRespawn: Boolean) {
        stopActiveProcessLocked()
        activeEngineId = engineId
        val path = enginePaths[engineId]
        if (path.isNullOrEmpty()) {
            emitLifecycle(0L, EVENT_SPAWN_FAILED, -1, "Missing binary for $engineId")
            return
        }
        if (processFactory == null && !File(path).exists()) {
            emitLifecycle(0L, EVENT_SPAWN_FAILED, -1, "Binary not found: $engineId")
            return
        }
        val epoch = epochSeq.incrementAndGet()
        activeEpoch.set(epoch)
        currentStartMs = System.currentTimeMillis()
        if (!isRespawn) {
            restartTimestampsMs.clear()
        }
        val proc = try {
            processFactory?.invoke(path)
                ?: ProcessBuilder(File(path).absolutePath)
                    .redirectErrorStream(false)
                    .start()
        } catch (t: Throwable) {
            activeEpoch.compareAndSet(epoch, 0L)
            emitLifecycle(epoch, EVENT_SPAWN_FAILED, -1, t.message ?: "spawn failed")
            return
        }

        activeProcess = proc
        activeWriter = BufferedWriter(OutputStreamWriter(proc.outputStream, StandardCharsets.UTF_8))

        val stderrRing = StringBuilder()
        val stderrLock = Any()

        val stdoutWorker = Thread({
            var lastInfoWakeNs = 0L
            try {
                BufferedReader(InputStreamReader(proc.inputStream, StandardCharsets.UTF_8)).use { br ->
                    while (running.get() && activeEpoch.get() == epoch) {
                        val line = br.readLine() ?: break
                        if (line.isNotEmpty()) {
                            bridge.feedEpochLine(epoch, line.toByteArray(StandardCharsets.UTF_8))
                            if (line == "uciok" || line == "readyok" || line.startsWith("bestmove ") || line.startsWith("info string CRITICAL ERROR:")) {
                                lastInfoWakeNs = System.nanoTime()
                                onLifecycleWake?.invoke()
                            } else if (line.startsWith("info ") || line.contains("evaluation")) {
                                val nowNs = System.nanoTime()
                                if (nowNs - lastInfoWakeNs >= INFO_WAKE_COALESCE_NS) {
                                    lastInfoWakeNs = nowNs
                                    onLifecycleWake?.invoke()
                                }
                            }
                        }
                    }
                }
            } catch (_: Throwable) {
                // Exit waiter reports authoritative termination to supervisor.
            }
        }, "jchess-uci-stdout-$epoch").apply {
            isDaemon = true
            start()
        }

        val stderrWorker = Thread({
            try {
                BufferedReader(InputStreamReader(proc.errorStream, StandardCharsets.UTF_8)).use { br ->
                    while (running.get() && activeEpoch.get() == epoch) {
                        val line = br.readLine() ?: break
                        if (line.isNotEmpty()) {
                            synchronized(stderrLock) {
                                if (stderrRing.isNotEmpty()) stderrRing.append('\n')
                                stderrRing.append(line)
                                if (stderrRing.length > STDERR_RING_CAP) {
                                    stderrRing.delete(0, stderrRing.length - STDERR_RING_CAP)
                                }
                            }
                        }
                    }
                }
            } catch (_: Throwable) {
                // Ignore stderr drain interruption during shutdown.
            }
        }, "jchess-uci-stderr-$epoch").apply {
            isDaemon = true
            start()
        }

        val exitWorker = Thread({
            val exitCode = try {
                proc.waitFor()
            } catch (_: InterruptedException) {
                Thread.currentThread().interrupt()
                -1
            }
            try {
                stdoutWorker.join(150L)
                stderrWorker.join(100L)
            } catch (_: InterruptedException) {
                Thread.currentThread().interrupt()
            }
            val tail = synchronized(stderrLock) { stderrRing.toString() }
            supervisor?.execute { onProcessExitedLocked(epoch, engineId, exitCode, tail) }
        }, "jchess-uci-waiter-$epoch").apply {
            isDaemon = true
            start()
        }

        activeStdoutThread = stdoutWorker
        activeStderrThread = stderrWorker
        activeExitThread = exitWorker

        emitLifecycle(epoch, EVENT_STARTED, 0, engineId)
    }

    private fun onWriteFailedLocked(epoch: Long, engineId: String, msg: String) {
        if (!running.get() || activeEpoch.get() != epoch) return
        emitLifecycle(epoch, EVENT_WRITE_FAILED, -1, msg)
        stopActiveProcessLocked()
        scheduleBackoffRespawnLocked(engineId)
    }

    private fun onProcessExitedLocked(epoch: Long, engineId: String, exitCode: Int, stderrTail: String) {
        // Stale reader/waiter from a superseded incarnation MUST NOT clobber the active epoch.
        if (!running.get() || activeEpoch.get() != epoch) return
        activeWriter = null
        activeProcess = null
        emitLifecycle(epoch, EVENT_EXITED, exitCode, stderrTail)
        scheduleBackoffRespawnLocked(engineId)
    }

    private fun scheduleBackoffRespawnLocked(engineId: String) {
        val nowMs = System.currentTimeMillis()
        // Reset restart budget only after sustained healthy uptime (>= 15s), never on a single PV.
        if (currentStartMs > 0L && nowMs - currentStartMs >= HEALTHY_RESET_MS) {
            restartTimestampsMs.clear()
        }
        while (restartTimestampsMs.isNotEmpty() && nowMs - restartTimestampsMs.first() > RESTART_WINDOW_MS) {
            restartTimestampsMs.removeFirst()
        }
        if (restartTimestampsMs.size >= backoffScheduleMs.size) {
            return
        }
        val delayMs = backoffScheduleMs[restartTimestampsMs.size]
        restartTimestampsMs.addLast(nowMs)
        val expectedEpoch = activeEpoch.get()
        supervisor?.schedule({
            if (running.get() && activeEpoch.get() == expectedEpoch && activeEngineId == engineId) {
                spawnEngineLocked(engineId, isRespawn = true)
            }
        }, delayMs, TimeUnit.MILLISECONDS)
    }

    private fun stopActiveProcessLocked() {
        val proc = activeProcess
        activeProcess = null
        val bw = activeWriter
        activeWriter = null
        try {
            bw?.write("quit\n")
            bw?.flush()
            bw?.close()
        } catch (_: Exception) {
            // Ignore write errors during teardown.
        }
        activeStdoutThread?.interrupt()
        activeStderrThread?.interrupt()
        activeExitThread?.interrupt()
        proc?.destroyForcibly()
        activeStdoutThread = null
        activeStderrThread = null
        activeExitThread = null
    }

    fun stop() {
        if (!running.compareAndSet(true, false)) return
        activeEpoch.set(0L)
        bridge.wakeWaiters()
        stdinThread?.interrupt()
        stdinThread = null
        val sup = supervisor
        supervisor = null
        if (sup != null) {
            try {
                sup.submit { stopActiveProcessLocked() }.get(500L, TimeUnit.MILLISECONDS)
            } catch (_: Exception) {
                stopActiveProcessLocked()
            }
            sup.shutdownNow()
        } else {
            stopActiveProcessLocked()
        }
    }

    companion object {
        const val EVENT_STARTED: Int = 1
        const val EVENT_EXITED: Int = 2
        const val EVENT_SPAWN_FAILED: Int = 3
        const val EVENT_WRITE_FAILED: Int = 4

        private const val STDERR_RING_CAP: Int = 16_384
        private const val RESTART_WINDOW_MS: Long = 60_000L
        private const val HEALTHY_RESET_MS: Long = 15_000L
        private const val INFO_WAKE_COALESCE_NS: Long = 125_000_000L

        @JvmStatic
        external fun nativeFeedLine(line: ByteArray): Boolean

        @JvmStatic
        external fun nativeFeedEpochLine(epoch: Long, line: ByteArray): Boolean

        @JvmStatic
        external fun nativeFeedLifecycle(epoch: Long, kind: Int, code: Int, detail: ByteArray): Boolean

        @JvmStatic
        external fun nativePopCmd(): ByteArray?

        @JvmStatic
        external fun nativePopCmdWait(timeoutMs: Int): ByteArray?

        @JvmStatic
        external fun nativePopClipReq(): ByteArray?

        @JvmStatic
        external fun nativePopClipReqWait(timeoutMs: Int): ByteArray?

        @JvmStatic
        external fun nativeWakeWaiters()

        @JvmStatic
        external fun nativeSetBuildInfo(
            isRelease: Boolean,
            includeDetails: Boolean,
            commitSha: ByteArray,
            buildTimestampUtc: ByteArray,
        )

        @JvmStatic
        external fun nativeFeedClipText(text: ByteArray): Boolean

        @JvmStatic
        external fun nativeExportPng(
            fen: ByteArray,
            themeId: ByteArray,
            pieceTheme: ByteArray,
            flipped: Boolean,
            assetsDir: ByteArray,
            outPath: ByteArray,
        ): Boolean

        @JvmStatic
        external fun nativeExportGif(
            fensCsv: ByteArray,
            themeId: ByteArray,
            pieceTheme: ByteArray,
            flipped: Boolean,
            assetsDir: ByteArray,
            outPath: ByteArray,
        ): Boolean

        @JvmStatic
        external fun nativeMaia2EloCategory(elo: Int): Long

        @JvmStatic
        external fun nativeMaia2EncodeBoard(fen: ByteArray): FloatArray?

        @JvmStatic
        external fun nativeMaia2DecodeLogits(
            fen: ByteArray,
            eloSelf: Int,
            legalCsv: ByteArray,
            logits: FloatArray,
            valueRaw: Float,
            hasValue: Boolean,
        ): ByteArray?
    }
}
