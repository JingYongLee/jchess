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
    private val executablePath: String,
    private val onClipboardRequest: ((String) -> Unit)? = null,
) {
    private val running = AtomicBoolean(false)
    @Volatile private var process: Process? = null
    private var readerThread: Thread? = null
    private var writerThread: Thread? = null

    fun start() {
        if (!running.compareAndSet(false, true)) return
        val bin = File(executablePath)
        if (!bin.exists()) {
            running.set(false)
            return
        }
        try {
            val proc = ProcessBuilder(bin.absolutePath)
                .redirectErrorStream(true)
                .start()
            process = proc

            readerThread = Thread({
                try {
                    BufferedReader(InputStreamReader(proc.inputStream, StandardCharsets.UTF_8)).use { br ->
                        while (running.get()) {
                            val line = br.readLine() ?: break
                            if (line.isNotEmpty()) {
                                nativeFeedLine(line.toByteArray(StandardCharsets.UTF_8))
                            }
                        }
                    }
                } catch (t: Throwable) {
                    Log.e("jchess_uci", "reader error", t)
                }
            }, "jchess-uci-reader").apply {
                isDaemon = true
                start()
            }

            writerThread = Thread({
                try {
                    BufferedWriter(OutputStreamWriter(proc.outputStream, StandardCharsets.UTF_8)).use { bw ->
                        while (running.get()) {
                            val cmdBytes = nativePopCmd()
                            if (cmdBytes != null && cmdBytes.isNotEmpty()) {
                                bw.write(String(cmdBytes, StandardCharsets.UTF_8))
                                bw.newLine()
                                bw.flush()
                            } else {
                                val clipBytes = nativePopClipReq()
                                if (clipBytes != null && clipBytes.isNotEmpty()) {
                                    onClipboardRequest?.invoke(String(clipBytes, StandardCharsets.UTF_8))
                                } else {
                                    Thread.sleep(10L)
                                }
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
        } catch (_: Exception) {
            running.set(false)
        }
    }

    fun stop() {
        if (!running.compareAndSet(true, false)) return
        val proc = process
        process = null
        try {
            proc?.outputStream?.apply {
                write("quit\n".toByteArray(StandardCharsets.UTF_8))
                flush()
            }
        } catch (_: Exception) {
            // Ignore write errors during shutdown
        }
        writerThread?.interrupt()
        readerThread?.interrupt()
        proc?.destroyForcibly()
        writerThread = null
        readerThread = null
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
    }
}
