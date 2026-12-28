package io.github.xxxaria.otpbridge.net

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities

/** Whether the phone is on a local network (Wi-Fi or Ethernet) where a laptop could be reached directly. */
class LocalNetwork(context: Context) {
    private val cm = context.getSystemService(ConnectivityManager::class.java)

    @Suppress("DEPRECATION") // allNetworks: Wi-Fi without internet is not the default network, but still local
    fun available(): Boolean = cm.allNetworks.any { network ->
        cm.getNetworkCapabilities(network)?.let {
            it.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) || it.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET)
        } == true
    }
}
