package io.github.xxxaria.otpbridge.core

import org.json.JSONObject
import java.net.URI
import java.net.URLDecoder
import java.security.MessageDigest

/**
 * OTP Bridge protocol v1, phone side. Specification: docs/protocol.md.
 * Mirrors the phone functions in laptop/src/otp_bridge/protocol.py.
 */
const val PROTOCOL_VERSION = 1
const val SECRET_SIZE = 16
const val SAS_NONCE_SIZE = 32
const val DEFAULT_RELAY = "https://ntfy.sh"

private val TOPIC_RE = Regex("^[A-Za-z0-9_-]{1,64}$")

/** The content of the laptop's pairing QR code. */
data class PairLink(
    val laptopId: String,
    val laptopKey: ByteArray,
    val secret: ByteArray,
    val name: String,
    val hosts: List<String>,
    val port: Int,
    val topic: String,
) {
    override fun equals(other: Any?): Boolean = other is PairLink && laptopId == other.laptopId &&
        laptopKey.contentEquals(other.laptopKey) && secret.contentEquals(other.secret) &&
        name == other.name && hosts == other.hosts && port == other.port && topic == other.topic

    override fun hashCode(): Int = laptopId.hashCode()

    override fun toString(): String = "PairLink(laptop=$name, id=$laptopId)" // never print the secret

    companion object {
        /** Throws [IllegalArgumentException] with a readable message if it is not a valid link. */
        fun parse(text: String, crypto: Crypto): PairLink {
            val uri = try {
                URI(text.trim())
            } catch (e: Exception) {
                throw IllegalArgumentException("This is not an OTP Bridge pairing code.")
            }
            require(uri.scheme == "otpbridge" && uri.host == "pair") { "This is not an OTP Bridge pairing code." }
            val q = (uri.rawQuery ?: "").split("&").filter { "=" in it }.associate {
                val (k, v) = it.split("=", limit = 2)
                URLDecoder.decode(k, Charsets.UTF_8) to URLDecoder.decode(v, Charsets.UTF_8)
            }
            require(q["v"] == PROTOCOL_VERSION.toString()) { "This pairing code needs a newer version of the app." }
            val key = try {
                Crypto.b64d(q["k"], KEY_SIZE)
            } catch (e: ProtocolException) {
                throw IllegalArgumentException("The pairing code is damaged.")
            }
            val secret = try {
                Crypto.b64d(q["s"], SECRET_SIZE)
            } catch (e: ProtocolException) {
                throw IllegalArgumentException("The pairing code is damaged.")
            }
            val topic = q["t"].orEmpty()
            require(TOPIC_RE.matches(topic)) { "The pairing code is damaged." }
            val port = q["p"]?.toIntOrNull() ?: 0
            require(port in 1..65535) { "The pairing code is damaged." }
            val hosts = q["h"].orEmpty().split(",").filter { it.isNotBlank() }
            val name = q["n"].orEmpty().trim().take(40).ifEmpty { "Laptop" }
            return PairLink(crypto.deviceId(key), key, secret, name, hosts, port, topic)
        }
    }
}

/** What the laptop says after a successful pairing (opened from a sealed reply). */
data class Welcome(val id: String, val name: String, val topic: String, val port: Int, val relay: String = DEFAULT_RELAY)

class Protocol(private val crypto: Crypto) {

    // ── Sealed objects ───────────────────────────────────────────────

    fun seal(senderSecret: ByteArray, recipientPublic: ByteArray, payload: JSONObject,
             nonce: ByteArray? = null): JSONObject {
        val (n, c) = if (nonce == null) {
            crypto.seal(senderSecret, recipientPublic, payload.toString().toByteArray())
        } else {
            crypto.seal(senderSecret, recipientPublic, payload.toString().toByteArray(), nonce)
        }
        return JSONObject().put("v", PROTOCOL_VERSION).put("n", Crypto.b64e(n)).put("c", Crypto.b64e(c))
    }

    fun openSealed(recipientSecret: ByteArray, senderPublic: ByteArray, envelope: JSONObject): JSONObject {
        val nonce = Crypto.b64d(envelope.optString("n", null), NONCE_SIZE)
        val ct = Crypto.b64d(envelope.optString("c", null))
        val plain = crypto.open(recipientSecret, senderPublic, nonce, ct)
        return try {
            JSONObject(String(plain, Charsets.UTF_8))
        } catch (e: Exception) {
            throw ProtocolException("malformed")
        }
    }

    // ── Pairing ──────────────────────────────────────────────────────

    fun buildPairRequest(phoneSecret: ByteArray, link: PairLink, phoneName: String): JSONObject {
        val inner = JSONObject()
            .put("secret", Crypto.b64e(link.secret))
            .put("name", phoneName)
            .put("platform", "android")
        return seal(phoneSecret, link.laptopKey, inner)
            .put("pk", Crypto.b64e(crypto.sodium.publicKeyOf(phoneSecret)))
    }

    fun openWelcome(phoneSecret: ByteArray, laptopKey: ByteArray, reply: JSONObject): Welcome {
        val w = openSealed(phoneSecret, laptopKey, reply)
        if (!w.optBoolean("ok")) throw ProtocolException("rejected")
        return Welcome(w.getString("id"), w.optString("name", "Laptop"), w.optString("topic", ""), w.optInt("port", 0),
            w.optString("relay", DEFAULT_RELAY).trimEnd('/').ifEmpty { DEFAULT_RELAY })
    }

    fun buildSasStart(phoneSecret: ByteArray, code: String, phoneName: String): JSONObject = JSONObject()
        .put("v", PROTOCOL_VERSION)
        .put("code", code)
        .put("pk", Crypto.b64e(crypto.sodium.publicKeyOf(phoneSecret)))
        .put("name", phoneName)

    fun sasCommitment(laptopKey: ByteArray, phoneKey: ByteArray, laptopNonce: ByteArray): ByteArray =
        crypto.hash("otp-bridge/v1/sas-commit".toByteArray(), laptopKey, phoneKey, laptopNonce)

    /** The laptop's revealed nonce must match what it committed to; otherwise stop: an attack. */
    fun sasCommitOk(laptopKey: ByteArray, phoneKey: ByteArray, laptopNonce: ByteArray, commit: ByteArray): Boolean =
        MessageDigest.isEqual(sasCommitment(laptopKey, phoneKey, laptopNonce), commit)

    fun sasWords(phoneKey: ByteArray, laptopKey: ByteArray, phoneNonce: ByteArray, laptopNonce: ByteArray): List<String> =
        SasWords.wordsFor(crypto.hash("otp-bridge/v1/sas".toByteArray(), phoneKey, laptopKey, phoneNonce, laptopNonce, size = 4))

    fun buildSasConfirm(phoneSecret: ByteArray, laptopKey: ByteArray, session: String, confirm: Boolean): JSONObject =
        seal(phoneSecret, laptopKey, JSONObject().put("confirm", confirm)).put("session", session)

    // ── Codes ────────────────────────────────────────────────────────

    fun buildCode(phoneSecret: ByteArray, laptopKey: ByteArray, laptopId: String, seq: Long, code: String,
                  source: String, timestampMs: Long, nonce: ByteArray? = null): JSONObject {
        val inner = JSONObject()
            .put("to", laptopId)
            .put("seq", seq)
            .put("ts", timestampMs)
            .put("code", code)
            .put("src", source.take(40))
        return seal(phoneSecret, laptopKey, inner, nonce)
            .put("from", crypto.deviceId(crypto.sodium.publicKeyOf(phoneSecret)))
    }

    /** Returns the laptop's result word ("copied+shown", "paused", …) if the ack is genuine. */
    fun openAck(phoneSecret: ByteArray, laptopKey: ByteArray, reply: JSONObject, seq: Long): String {
        val ack = openSealed(phoneSecret, laptopKey, reply)
        if (ack.optLong("ack", -1) != seq) throw ProtocolException("rejected")
        return ack.optString("result", "unknown")
    }
}
