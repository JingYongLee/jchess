package io.github.jingyonglee.jchess

import android.os.Bundle
import android.system.Os
import androidx.activity.ComponentActivity
import androidx.activity.enableEdgeToEdge
import java.io.File
import org.bloodlang.ui.BloodView

class MainActivity : ComponentActivity() {
    private var engineHost: EngineProcessHost? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()

        val dbPath = File(filesDir, "jchess.db").absolutePath
        val openingsFile = extractAssetIfMissing("openings/names.tsv", File(filesDir, "openings/names.tsv"))
        val stockfishPath = File(applicationInfo.nativeLibraryDir, "libstockfish.so").absolutePath

        Os.setenv("JCHESS_DB_PATH", dbPath, true)
        if (openingsFile != null) {
            Os.setenv("JCHESS_OPENINGS_PATH", openingsFile.absolutePath, true)
        }
        if (File(stockfishPath).exists()) {
            Os.setenv("JCHESS_ENGINE_PATH", stockfishPath, true)
        }

        System.loadLibrary("jchess")
        val view = BloodView(this, BloodView.Blending.SRGB)
        view.id = R.id.blood_surface
        view.setDarkStatusBarIcons(false)
        setContentView(view)

        if (File(stockfishPath).exists()) {
            engineHost = EngineProcessHost(stockfishPath).also { it.start() }
        }
    }

    override fun onDestroy() {
        engineHost?.stop()
        engineHost = null
        super.onDestroy()
    }

    private fun extractAssetIfMissing(assetPath: String, target: File): File? {
        if (target.exists() && target.length() > 0L) {
            return target
        }
        return try {
            target.parentFile?.mkdirs()
            assets.open(assetPath).use { input ->
                target.outputStream().use { output ->
                    input.copyTo(output)
                }
            }
            target
        } catch (_: Exception) {
            null
        }
    }
}
