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

private enum class Page { Home, Sources, PairQr, PairCode }

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            OtpTheme {
                var page by rememberSaveable { mutableStateOf(Page.Home) }
                if (page != Page.Home) BackHandler { page = Page.Home }
                when (page) {
                    Page.Home -> HomeScreen(
                        onPair = { page = if (it == PairMode.Qr) Page.PairQr else Page.PairCode },
                        onSources = { page = Page.Sources },
                    )
                    Page.Sources -> SourcesScreen(onBack = { page = Page.Home })
                    Page.PairQr, Page.PairCode -> PairScreen(
                        viewModel<PairViewModel>(),
                        if (page == Page.PairQr) PairMode.Qr else PairMode.Code,
                        onClose = { page = Page.Home },
                    )
                }
            }
        }
    }
}
