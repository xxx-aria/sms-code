package io.github.xxxaria.otpbridge.tile

import android.content.ComponentName
import android.content.Context
import android.service.quicksettings.Tile
import android.service.quicksettings.TileService
import io.github.xxxaria.otpbridge.OtpApp

/** Quick Settings tile: tap to pause or resume sending codes. */
class PauseTileService : TileService() {
    private val store get() = (application as OtpApp).store

    override fun onStartListening() = refresh()

    override fun onClick() {
        store.active = !store.active
        refresh()
    }

    private fun refresh() {
        val tile = qsTile ?: return
        val active = store.active
        tile.state = if (active) Tile.STATE_ACTIVE else Tile.STATE_INACTIVE
        tile.label = "OTP Bridge"
        tile.subtitle = if (active) "On" else "Paused"
        tile.stateDescription = if (active) "Sending codes to the laptop" else "Paused"
        tile.updateTile()
    }

    companion object {
        /** Ask Android to redraw the tile after the state changed inside the app. */
        fun requestRefresh(context: Context) =
            requestListeningState(context, ComponentName(context, PauseTileService::class.java))
    }
}
