package io.github.jingyonglee.jchess

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.enableEdgeToEdge
import org.bloodlang.ui.BloodView

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        System.loadLibrary("jchess")
        val view = BloodView(this, BloodView.Blending.SRGB)
        view.id = R.id.blood_surface
        view.setDarkStatusBarIcons(false)
        setContentView(view)
    }
}
