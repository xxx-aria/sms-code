package io.github.xxxaria.otpbridge.ui

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import io.github.xxxaria.otpbridge.OtpApp
import io.github.xxxaria.otpbridge.core.Crypto
import io.github.xxxaria.otpbridge.core.PairLink
import io.github.xxxaria.otpbridge.core.ProtocolException
import io.github.xxxaria.otpbridge.core.SAS_NONCE_SIZE
import io.github.xxxaria.otpbridge.data.Laptop
import io.github.xxxaria.otpbridge.net.FoundLaptop
import io.github.xxxaria.otpbridge.net.HttpResult
import io.github.xxxaria.otpbridge.net.postJson
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.IOException

/** Every step of pairing, for the screens to show. */
sealed interface PairStep {
    data object Scanning : PairStep
    data class ConfirmQr(val link: PairLink) : PairStep
    data object Searching : PairStep
    data class ChooseLaptop(val found: List<FoundLaptop>) : PairStep
    data object NoneFound : PairStep
    data class EnterCode(val laptop: FoundLaptop, val error: String? = null) : PairStep
    data class Words(val words: List<String>) : PairStep
    data class Working(val text: String) : PairStep
    data class Done(val laptopName: String) : PairStep
    data class Failed(val message: String) : PairStep
}

class PairViewModel(application: Application) : AndroidViewModel(application) {
    private val app = application as OtpApp
    private val _step = MutableStateFlow<PairStep>(PairStep.Scanning)
    val step: StateFlow<PairStep> = _step

    private var sas: SasSession? = null

    private class SasSession(val laptop: FoundLaptop, val session: String, val laptopKey: ByteArray)

    // ── QR code ──────────────────────────────────────────────────────

    fun startScan() {
        _step.value = PairStep.Scanning
    }

    /** Returns an error text for codes that are not ours, so the scanner keeps going. */
    fun onScanned(text: String): String? {
        val link = try {
            PairLink.parse(text, app.crypto)
        } catch (e: IllegalArgumentException) {
            return e.message
        }
        _step.value = PairStep.ConfirmQr(link)
        return null
    }

    fun pairWithQr(link: PairLink) = viewModelScope.launch {
        _step.value = PairStep.Working("Pairing with ${link.name}…")
        _step.value = withContext(Dispatchers.IO) {
            val secret = app.store.phoneSecret
            val request = app.protocol.buildPairRequest(secret, link, app.store.phoneName)
            var reachable: Pair<String, HttpResult>? = null
            for (host in link.hosts) {
                try {
                    reachable = host to postJson("http://$host:${link.port}/v1/pair", request)
                    break
                } catch (e: IOException) {
                    continue
                }
            }
            val (host, result) = reachable ?: return@withContext PairStep.Failed(UNREACHABLE)
            if (result.status != 200) return@withContext PairStep.Failed(explain(result.error))
            try {
                val welcome = app.protocol.openWelcome(secret, link.laptopKey, result.body)
                app.store.saveLaptop(Laptop(link.laptopId, welcome.name, Crypto.b64e(link.laptopKey),
                    listOf(host) + link.hosts.filter { it != host }, link.port, welcome.topic.ifEmpty { link.topic },
                    relay = welcome.relay))
                PairStep.Done(welcome.name)
            } catch (e: ProtocolException) {
                PairStep.Failed("The answer did not come from that laptop. Pairing stopped.")
            }
        }
    }

    // ── Backup code + words ──────────────────────────────────────────

    fun startCodePairing() = viewModelScope.launch {
        _step.value = PairStep.Searching
        val found = app.discovery.browse(3000).filter { it.pairing }
        _step.value = when (found.size) {
            0 -> PairStep.NoneFound
            1 -> PairStep.EnterCode(found[0])
            else -> PairStep.ChooseLaptop(found)
        }
    }

    fun chooseLaptop(laptop: FoundLaptop) {
        _step.value = PairStep.EnterCode(laptop)
    }

    fun submitCode(laptop: FoundLaptop, code: String) = viewModelScope.launch {
        _step.value = PairStep.Working("Checking the code…")
        _step.value = withContext(Dispatchers.IO) { startSas(laptop, code) }
    }

    private fun startSas(laptop: FoundLaptop, code: String): PairStep {
        val secret = app.store.phoneSecret
        val phoneKey = app.crypto.sodium.publicKeyOf(secret)
        val base = "http://${laptop.host}:${laptop.port}"
        return try {
            val start = postJson("$base/v1/pair/sas/start", app.protocol.buildSasStart(secret, code, app.store.phoneName))
            if (start.status != 200) {
                return if (start.error == "wrong-code") {
                    val left = start.body.optInt("attempts_left", 0)
                    PairStep.EnterCode(laptop, "Wrong code. $left attempt${if (left == 1) "" else "s"} left.")
                } else PairStep.Failed(explain(start.error))
            }
            val laptopKey = Crypto.b64d(start.body.getString("pk"), 32)
            val session = start.body.getString("session")
            val commit = Crypto.b64d(start.body.getString("commit"), 32)
            val phoneNonce = app.crypto.sodium.randomBytes(SAS_NONCE_SIZE)
            val reveal = postJson("$base/v1/pair/sas/reveal",
                JSONObject().put("v", 1).put("session", session).put("nonce", Crypto.b64e(phoneNonce)))
            if (reveal.status != 200) return PairStep.Failed(explain(reveal.error))
            val laptopNonce = Crypto.b64d(reveal.body.getString("nonce"), SAS_NONCE_SIZE)
            if (!app.protocol.sasCommitOk(laptopKey, phoneKey, laptopNonce, commit)) {
                return PairStep.Failed("The laptop's answer does not add up (possible attack). Pairing stopped.")
            }
            sas = SasSession(laptop, session, laptopKey)
            PairStep.Words(app.protocol.sasWords(phoneKey, laptopKey, phoneNonce, laptopNonce))
        } catch (e: IOException) {
            PairStep.Failed(UNREACHABLE)
        } catch (e: Exception) {
            PairStep.Failed("The laptop sent an unexpected answer. Pairing stopped.")
        }
    }

    fun answerWords(match: Boolean) = viewModelScope.launch {
        val s = sas ?: return@launch
        _step.value = PairStep.Working(if (match) "Waiting for you to confirm on the laptop…" else "Stopping…")
        _step.value = withContext(Dispatchers.IO) {
            val secret = app.store.phoneSecret
            val base = "http://${s.laptop.host}:${s.laptop.port}"
            try {
                val reply = postJson("$base/v1/pair/sas/confirm",
                    app.protocol.buildSasConfirm(secret, s.laptopKey, s.session, match), readTimeoutMs = 130_000)
                if (!match) return@withContext PairStep.Failed("You said the words do not match. Pairing stopped.")
                if (reply.status != 200) return@withContext PairStep.Failed(explain(reply.error))
                val welcome = app.protocol.openWelcome(secret, s.laptopKey, reply.body)
                app.store.saveLaptop(Laptop(welcome.id, welcome.name, Crypto.b64e(s.laptopKey), listOf(s.laptop.host),
                    if (welcome.port > 0) welcome.port else s.laptop.port, welcome.topic, relay = welcome.relay))
                PairStep.Done(welcome.name)
            } catch (e: IOException) {
                PairStep.Failed(UNREACHABLE)
            } catch (e: ProtocolException) {
                PairStep.Failed("The answer did not come from that laptop. Pairing stopped.")
            } finally {
                sas = null
            }
        }
    }

    private fun explain(error: String): String = when (error) {
        "not-pairing" -> "The laptop is not waiting for a phone. Run otp pair on it again."
        "rejected" -> "The laptop refused this pairing."
        "wrong-code" -> "Wrong code."
        "busy" -> "Another phone is pairing with that laptop right now."
        "timeout" -> "Nobody confirmed on the laptop in time."
        "rate-limited" -> "Too many attempts. Wait a minute and try again."
        else -> "Pairing failed ($error)."
    }

    companion object {
        const val UNREACHABLE = "Can't reach the laptop. Are both on the same Wi-Fi? Does otp doctor on the laptop show any firewall problem?"
    }
}
