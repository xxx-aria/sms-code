package io.github.xxxaria.otpbridge.deliver

import io.github.xxxaria.otpbridge.core.ProtocolException
import io.github.xxxaria.otpbridge.core.Protocol
import io.github.xxxaria.otpbridge.data.Laptop
import io.github.xxxaria.otpbridge.data.Store
import io.github.xxxaria.otpbridge.net.Discovery
import io.github.xxxaria.otpbridge.net.postJson
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.withContext
import java.io.IOException

data class Outcome(val laptopId: String, val laptopName: String, val ok: Boolean, val message: String)

/**
 * Sends one code to every paired laptop, in parallel. Only the code and the source
 * name are sent, encrypted for each laptop separately. Nothing is kept afterwards
 * except a short-lived memory of recent codes to avoid sending the same code twice.
 */
class Delivery(
    private val store: Store,
    private val protocol: Protocol,
    private val discovery: Discovery,
    private val notifier: Notifier,
) {
    private val recent = LinkedHashMap<String, Long>()

    @Synchronized
    private fun isDuplicate(code: String, now: Long): Boolean {
        recent.entries.removeAll { now - it.value > DUPLICATE_WINDOW_MS }
        if (recent.containsKey(code)) return true
        recent[code] = now
        return false
    }

    suspend fun deliver(code: String, source: String, skipDuplicates: Boolean = true): List<Outcome> =
        withContext(Dispatchers.IO) {
            val laptops = store.laptops()
            if (laptops.isEmpty()) return@withContext emptyList()
            val now = System.currentTimeMillis()
            if (skipDuplicates && isDuplicate(code, now)) return@withContext emptyList()

            val secret = store.phoneSecret
            val seq = store.nextSeq()
            val outcomes = coroutineScope {
                laptops.map { laptop -> async { deliverTo(laptop, secret, seq, code, source, now) } }.awaitAll()
            }
            for (o in outcomes) {
                if (o.ok) notifier.clearFailure(o.laptopId) else notifier.deliveryFailed(o.laptopId, o.laptopName, o.message)
            }
            outcomes
        }

    private suspend fun deliverTo(laptop: Laptop, secret: ByteArray, seq: Long, code: String, source: String,
                                  ts: Long): Outcome {
        val envelope = protocol.buildCode(secret, laptop.rawKey, laptop.id, seq, code, source, ts)
        val tried = mutableSetOf<String>()

        suspend fun attempt(host: String): Outcome? {
            tried += host
            val result = try {
                postJson("http://$host:${laptop.port}/v1/code", envelope)
            } catch (e: IOException) {
                return null
            }
            return interpret(laptop, host, result.status, result.body, seq, secret, result.error)
        }

        for (host in laptop.hosts) {
            attempt(host)?.let { return it }
        }
        // Not where it used to be: look it up on the local network by its id.
        val found = discovery.find(laptop.id)
        if (found != null && found.host !in tried) {
            attempt(found.host)?.let { return it }
        }
        val message = "${laptop.name} is not reachable. Is it on, and on the same Wi-Fi?"
        store.updateLaptop(laptop.id) { it.copy(lastError = message, lastErrorAt = System.currentTimeMillis()) }
        return Outcome(laptop.id, laptop.name, false, message)
    }

    private fun interpret(laptop: Laptop, host: String, status: Int, body: org.json.JSONObject, seq: Long,
                          secret: ByteArray, error: String): Outcome {
        val (ok, message) = when {
            status == 200 -> try {
                val result = protocol.openAck(secret, laptop.rawKey, body, seq)
                true to if (result == "paused") "Delivered (the laptop is paused)" else "Delivered"
            } catch (e: ProtocolException) {
                false to "The answer was not signed by ${laptop.name}."
            }
            error == "replay" -> true to "Delivered"
            error == "unknown-device" -> false to "${laptop.name} no longer knows this phone. Pair again."
            error == "stale" -> false to "${laptop.name} refused the code as too old. Check the time on both devices."
            error == "rate-limited" -> false to "${laptop.name} is refusing requests for a minute."
            else -> false to "${laptop.name} refused the code ($error)."
        }
        val now = System.currentTimeMillis()
        store.updateLaptop(laptop.id) { l ->
            val hosts = listOf(host) + l.hosts.filter { it != host }
            if (ok) l.copy(hosts = hosts, lastOk = now, lastError = null) else l.copy(hosts = hosts, lastError = message, lastErrorAt = now)
        }
        return Outcome(laptop.id, laptop.name, ok, message)
    }

    companion object {
        const val DUPLICATE_WINDOW_MS = 90_000L
    }
}
