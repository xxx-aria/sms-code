package io.github.xxxaria.otpbridge

import android.app.Application
import io.github.xxxaria.otpbridge.core.Crypto
import io.github.xxxaria.otpbridge.core.Protocol
import io.github.xxxaria.otpbridge.data.AndroidSodium
import io.github.xxxaria.otpbridge.data.Store
import io.github.xxxaria.otpbridge.deliver.Delivery
import io.github.xxxaria.otpbridge.deliver.Notifier
import io.github.xxxaria.otpbridge.net.Discovery
import io.github.xxxaria.otpbridge.net.LocalNetwork
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob

/** Holds the app-wide objects. Nothing here ever stores or logs a code. */
class OtpApp : Application() {
    val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    lateinit var crypto: Crypto
        private set
    lateinit var protocol: Protocol
        private set
    lateinit var store: Store
        private set
    lateinit var discovery: Discovery
        private set
    lateinit var notifier: Notifier
        private set
    lateinit var delivery: Delivery
        private set

    override fun onCreate() {
        super.onCreate()
        crypto = Crypto(AndroidSodium)
        protocol = Protocol(crypto)
        store = Store(this, crypto)
        discovery = Discovery(this)
        notifier = Notifier(this)
        delivery = Delivery(store, protocol, discovery, notifier, LocalNetwork(this))
    }
}
