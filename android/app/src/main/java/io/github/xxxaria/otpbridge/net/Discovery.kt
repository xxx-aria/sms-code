package io.github.xxxaria.otpbridge.net

import android.content.Context
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import android.os.Build
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import java.net.Inet4Address
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.Executors

/** A laptop announcing itself on the local network (mDNS `_otpbridge._tcp`). */
data class FoundLaptop(val id: String, val name: String, val host: String, val port: Int, val pairing: Boolean)

/** Finds laptops with Android's built-in mDNS support (NsdManager). */
class Discovery(context: Context) {
    private val nsd = context.getSystemService(NsdManager::class.java)
    private val executor = Executors.newSingleThreadExecutor()

    /** All OTP Bridge laptops that answer within [timeoutMs]. */
    suspend fun browse(timeoutMs: Long = 3000): List<FoundLaptop> = withContext(Dispatchers.IO) {
        val services = ConcurrentHashMap<String, NsdServiceInfo>()
        val listener = object : NsdManager.DiscoveryListener {
            override fun onServiceFound(info: NsdServiceInfo) {
                if (info.serviceName.startsWith("otp-bridge-")) services[info.serviceName] = info
            }
            override fun onServiceLost(info: NsdServiceInfo) {}
            override fun onDiscoveryStarted(serviceType: String) {}
            override fun onDiscoveryStopped(serviceType: String) {}
            override fun onStartDiscoveryFailed(serviceType: String, errorCode: Int) {}
            override fun onStopDiscoveryFailed(serviceType: String, errorCode: Int) {}
        }
        nsd.discoverServices(SERVICE_TYPE, NsdManager.PROTOCOL_DNS_SD, listener)
        try {
            delay(timeoutMs)
        } finally {
            runCatching { nsd.stopServiceDiscovery(listener) }
        }
        services.values.mapNotNull { resolve(it) }
    }

    /** The laptop with this id, if it is on the same network right now. */
    suspend fun find(id: String, timeoutMs: Long = 3000): FoundLaptop? =
        browse(timeoutMs).firstOrNull { it.id == id }

    private suspend fun resolve(info: NsdServiceInfo): FoundLaptop? = withTimeoutOrNull(2500) {
        val result = CompletableDeferred<NsdServiceInfo?>()
        if (Build.VERSION.SDK_INT >= 34) {
            val callback = object : NsdManager.ServiceInfoCallback {
                override fun onServiceInfoCallbackRegistrationFailed(errorCode: Int) { result.complete(null) }
                override fun onServiceUpdated(serviceInfo: NsdServiceInfo) {
                    if (serviceInfo.hostAddresses.isNotEmpty()) result.complete(serviceInfo)
                }
                override fun onServiceLost() {}
                override fun onServiceInfoCallbackUnregistered() {}
            }
            nsd.registerServiceInfoCallback(info, executor, callback)
            try {
                result.await()
            } finally {
                runCatching { nsd.unregisterServiceInfoCallback(callback) }
            }
        } else {
            @Suppress("DEPRECATION")
            nsd.resolveService(info, object : NsdManager.ResolveListener {
                override fun onResolveFailed(serviceInfo: NsdServiceInfo, errorCode: Int) { result.complete(null) }
                override fun onServiceResolved(serviceInfo: NsdServiceInfo) { result.complete(serviceInfo) }
            })
            result.await()
        }
    }?.let { toFound(it) }

    private fun toFound(info: NsdServiceInfo): FoundLaptop? {
        val attrs = info.attributes.mapValues { (_, v) -> v?.toString(Charsets.UTF_8).orEmpty() }
        val id = attrs["id"] ?: return null
        @Suppress("DEPRECATION")
        val addresses = if (Build.VERSION.SDK_INT >= 34) info.hostAddresses else listOfNotNull(info.host)
        val host = addresses.firstOrNull { it is Inet4Address }?.hostAddress ?: return null
        return FoundLaptop(id, attrs["name"] ?: "Laptop", host, info.port, attrs["pairing"] == "1")
    }

    companion object {
        const val SERVICE_TYPE = "_otpbridge._tcp"
    }
}
