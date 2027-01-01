package io.github.jingyonglee.jchess

import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest

/**
 * On-demand SHA-256 verified weight manager for Maia-2 FP16 ONNX models (~89 MB).
 * Downloads strictly on explicit user opt-in into `filesDir/weights/` using atomic temp rename.
 */
class Maia2WeightManager(private val weightsDir: File) {
    data class WeightSpec(
        val id: String,
        val fileName: String,
        val url: String,
        val expectedSha256: String,
        val sizeBytes: Long,
    )

    companion object {
        val MAIA2_RAPID_FP16 = WeightSpec(
            id = "maia2_rapid_onnx",
            fileName = "maia2_rapid.onnx",
            url = "https://huggingface.co/renatospc/maia2-rapid/resolve/main/maia2-rapid.onnx",
            expectedSha256 = "0586eb4c157f10087789d0d94c595e07bbb4063646ea70aa5bfaf48f29f94326",
            sizeBytes = 93_353_873L,
        )
    }

    fun weightFile(spec: WeightSpec = MAIA2_RAPID_FP16): File = File(weightsDir, spec.fileName)

    fun isInstalled(spec: WeightSpec = MAIA2_RAPID_FP16): Boolean {
        val f = weightFile(spec)
        return f.exists() && f.length() > 0L
    }

    fun downloadAndVerify(
        spec: WeightSpec = MAIA2_RAPID_FP16,
        onProgress: (Long, Long) -> Unit = { _, _ -> },
    ): Result<File> = runCatching {
        weightsDir.mkdirs()
        val target = weightFile(spec)
        val tmp = File(weightsDir, "${spec.fileName}.${System.nanoTime()}.tmp")
        val conn = (URL(spec.url).openConnection() as HttpURLConnection).apply {
            requestMethod = "GET"
            connectTimeout = 15_000
            readTimeout = 30_000
            setRequestProperty("User-Agent", "jchess-android/0.1.0")
        }
        try {
            val code = conn.responseCode
            require(code in 200..299) { "HTTP $code downloading ${spec.id}" }
            val total = conn.contentLengthLong.takeIf { it > 0L } ?: spec.sizeBytes
            val digest = MessageDigest.getInstance("SHA-256")
            var downloaded = 0L
            conn.inputStream.use { input ->
                FileOutputStream(tmp).use { output ->
                    val buf = ByteArray(16 * 1024)
                    while (true) {
                        val n = input.read(buf)
                        if (n <= 0) break
                        output.write(buf, 0, n)
                        digest.update(buf, 0, n)
                        downloaded += n
                        onProgress(downloaded, total)
                    }
                }
            }
            require(spec.expectedSha256.isNotEmpty()) { "Missing pinned SHA-256 for ${spec.id}" }
            val actual = digest.digest().joinToString("") { "%02x".format(it) }
            if (!actual.equals(spec.expectedSha256, ignoreCase = true)) {
                tmp.delete()
                error("SHA-256 mismatch for ${spec.id}: expected ${spec.expectedSha256}, got $actual")
            }
            if (!tmp.renameTo(target)) {
                val backup = File(weightsDir, "${spec.fileName}.bak")
                if (target.exists()) target.renameTo(backup)
                if (!tmp.renameTo(target)) {
                    if (backup.exists()) backup.renameTo(target)
                    tmp.delete()
                    error("Failed to finalize ${target.absolutePath}")
                }
                if (backup.exists()) backup.delete()
            }
            target
        } finally {
            conn.disconnect()
            if (tmp.exists()) {
                tmp.delete()
            }
        }
    }

    fun computeSha256(file: File): String {
        val digest = MessageDigest.getInstance("SHA-256")
        FileInputStream(file).use { input ->
            val buf = ByteArray(16 * 1024)
            while (true) {
                val n = input.read(buf)
                if (n <= 0) break
                digest.update(buf, 0, n)
            }
        }
        return digest.digest().joinToString("") { "%02x".format(it) }
    }
}
