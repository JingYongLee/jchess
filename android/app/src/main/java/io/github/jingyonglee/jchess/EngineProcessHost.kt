package io.github.jingyonglee.jchess

import android.util.Log
import java.io.BufferedReader
import java.io.BufferedWriter
import java.io.File
import java.io.InputStreamReader
import java.io.OutputStreamWriter
import java.nio.charset.StandardCharsets
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Lifecycle-bound background host for local Android UCI engines (e.g., 16 KiB-aligned
 * `libstockfish.so` from `applicationInfo.nativeLibraryDir`).
 *
 * Runs stdin writer and stdout reader on dedicated daemon threads and communicates with
 * `libjchess.so` via mutex-guarded C ring buffers (`engine_jni.c`), never blocking
 * Android's UI/Choreographer render thread.
 */
class EngineProcessHost(
    private val enginePaths: Map<String, String>,
    private val initialEngineId: String = "stockfish",
    private val onClipboardRequest: ((String) -> Unit)? = null,
) {
    private val running = AtomicBoolean(false)
    @Volatile private var process: Process? = null
    @Volatile private var activeWriter: BufferedWriter? = null
    @Volatile private var currentEngineId: String = initialEngineId
    @Volatile private var recentRespawns: Int = 0
    @Volatile private var lastSpawnMs: Long = 0L
    private var readerThread: Thread? = null
    private var writerThread: Thread? = null

    private fun spawnEngine(engineId: String, isRespawn: Boolean = false) {
        stopActiveProcess()
        currentEngineId = engineId
        val path = enginePaths[engineId] ?: return
        val bin = File(path)
        if (!bin.exists()) return
        val nowMs = System.currentTimeMillis()
        if (!isRespawn || nowMs - lastSpawnMs > 10_000L) {
            recentRespawns = 0
        }
        lastSpawnMs = nowMs
        try {
            val proc = ProcessBuilder(bin.absolutePath)
                .redirectErrorStream(true)
                .start()
            process = proc
            activeWriter = BufferedWriter(OutputStreamWriter(proc.outputStream, StandardCharsets.UTF_8))
            readerThread = Thread({
                try {
                    BufferedReader(InputStreamReader(proc.inputStream, StandardCharsets.UTF_8)).use { br ->
                        while (running.get() && process === proc) {
                            val line = br.readLine() ?: break
                            if (line.isNotEmpty()) {
                                if (line.startsWith("error", ignoreCase = true)) {
                                    Log.w("jchess_uci", "[$engineId] $line")
                                }
                                nativeFeedLine(line.toByteArray(StandardCharsets.UTF_8))
                            }
                        }
                    }
                } catch (t: Throwable) {
                    if (running.get() && process === proc) {
                        Log.e("jchess_uci", "reader error ($engineId)", t)
                    }
                } finally {
                    // Unexpected EOF/exit of the active engine: notify Blood to reset engine.Session
                    // and attempt a bounded respawn without tearing down writerThread.
                    if (running.get() && process === proc) {
                        Log.w("jchess_uci", "[$engineId] exited unexpectedly")
                        activeWriter = null
                        nativeFeedLine("__ENGINE_EXITED__".toByteArray(StandardCharsets.UTF_8))
                        if (recentRespawns < 3) {
                            recentRespawns += 1
                            try {
                                Thread.sleep(250L)
                            } catch (_: InterruptedException) {
                                Thread.currentThread().interrupt()
                            }
                            if (running.get() && process === proc) {
                                spawnEngine(currentEngineId, isRespawn = true)
                            }
                        }
                    }
                }
            }, "jchess-uci-reader-$engineId").apply {
                isDaemon = true
                start()
            }
        } catch (t: Throwable) {
            Log.e("jchess_uci", "spawn error ($engineId)", t)
        }
    }

    private fun stopActiveProcess() {
        val proc = process
        process = null
        val bw = activeWriter
        activeWriter = null
        try {
            bw?.write("quit\n")
            bw?.flush()
            bw?.close()
        } catch (_: Exception) {
            // Ignore write errors during shutdown
        }
        readerThread?.interrupt()
        proc?.destroyForcibly()
        readerThread = null
    }

    fun start() {
        if (!running.compareAndSet(false, true)) return
        spawnEngine(initialEngineId)
        writerThread = Thread({
            try {
                while (running.get()) {
                    val cmdBytes = nativePopCmd()
                    if (cmdBytes != null && cmdBytes.isNotEmpty()) {
                        val cmd = String(cmdBytes, StandardCharsets.UTF_8)
                        if (cmd.startsWith("__SWITCH__:")) {
                            val nextId = cmd.removePrefix("__SWITCH__:").trim()
                            spawnEngine(nextId, isRespawn = false)
                        } else {
                            val bw = activeWriter
                            if (bw != null) {
                                try {
                                    bw.write(cmd)
                                    bw.newLine()
                                    bw.flush()
                                } catch (ioe: java.io.IOException) {
                                    // Never let a broken engine stdin pipe kill writerThread
                                    // (which also services __SWITCH__ and nativePopClipReq).
                                    Log.w("jchess_uci", "stdin write failed (${currentEngineId}): ${ioe.message}")
                                    activeWriter = null
                                }
                            }
                        }
                    } else {
                        val clipBytes = nativePopClipReq()
                        if (clipBytes != null && clipBytes.isNotEmpty()) {
                            onClipboardRequest?.invoke(String(clipBytes, StandardCharsets.UTF_8))
                        } else {
                            Thread.sleep(10L)
                        }
                    }
                }
            } catch (_: InterruptedException) {
                Thread.currentThread().interrupt()
            } catch (t: Throwable) {
                Log.e("jchess_uci", "writer error", t)
            }
        }, "jchess-uci-writer").apply {
            isDaemon = true
            start()
        }
    }

    fun stop() {
        if (!running.compareAndSet(true, false)) return
        writerThread?.interrupt()
        stopActiveProcess()
        writerThread = null
    }

    companion object {
        @JvmStatic
        external fun nativeFeedLine(line: ByteArray): Boolean

        @JvmStatic
        external fun nativePopCmd(): ByteArray?

        @JvmStatic
        external fun nativePopClipReq(): ByteArray?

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
