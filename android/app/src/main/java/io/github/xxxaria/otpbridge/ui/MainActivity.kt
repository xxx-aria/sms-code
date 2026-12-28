package io.github.xxxaria.otpbridge.ui

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.lifecycle.viewmodel.compose.viewModel

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            OtpTheme {
                var pairing by rememberSaveable { mutableStateOf<PairMode?>(null) }
                val mode = pairing
                if (mode == null) {
                    HomeScreen(onPair = { pairing = it })
                } else {
                    BackHandler { pairing = null }
                    PairScreen(viewModel<PairViewModel>(), mode, onClose = { pairing = null })
                }
            }
        }
    }
}
