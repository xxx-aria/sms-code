package io.github.xxxaria.otpbridge.data

import android.content.Context
import android.os.Build
import android.provider.Settings
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import io.github.xxxaria.otpbridge.core.Crypto
import io.github.xxxaria.otpbridge.core.DEFAULT_RELAY
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import org.json.JSONArray
import org.json.JSONObject
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/** A paired laptop. Holds its public key and addresses; no codes. */
data class Laptop(
    val id: String,
    val name: String,
    val key: String, // base64url public key
    val hosts: List<String>,
    val port: Int,
    val topic: String,
    val pairedAt: Long = System.currentTimeMillis(),
    val lastOk: Long = 0,
    val lastError: String? = null,
    val lastErrorAt: Long = 0,
    val relay: String = DEFAULT_RELAY,
    val lastRelay: Long = 0, // last code handed to the relay (no receipt comes back)
) {
    val rawKey: ByteArray get() = Crypto.b64d(key, 32)

    fun toJson(): JSONObject = JSONObject()
        .put("id", id).put("name", name).put("key", key).put("hosts", JSONArray(hosts)).put("port", port)
        .put("topic", topic).put("pairedAt", pairedAt).put("lastOk", lastOk)
        .put("lastError", lastError ?: JSONObject.NULL).put("lastErrorAt", lastErrorAt)
        .put("relay", relay).put("lastRelay", lastRelay)

    companion object {
        fun fromJson(o: JSONObject) = Laptop(
            id = o.getString("id"), name = o.getString("name"), key = o.getString("key"),
            hosts = o.getJSONArray("hosts").let { a -> (0 until a.length()).map { a.getString(it) } },
            port = o.getInt("port"), topic = o.optString("topic"), pairedAt = o.optLong("pairedAt"),
            lastOk = o.optLong("lastOk"), lastError = if (o.isNull("lastError")) null else o.optString("lastError"),
            lastErrorAt = o.optLong("lastErrorAt"),
            relay = o.optString("relay", DEFAULT_RELAY), lastRelay = o.optLong("lastRelay"),
        )
    }
}

/**
 * Everything the app remembers, in private app storage (excluded from backups).
 * The phone's secret key is encrypted with a hardware-backed Android Keystore key.
 */
class Store(private val context: Context, private val crypto: Crypto) {
    private val prefs = context.getSharedPreferences("otpbridge", Context.MODE_PRIVATE)
    private val _version = MutableStateFlow(0)

    /** Bumped on every change, so the screen can refresh. */
    val version: StateFlow<Int> = _version

    private fun changed() {
        _version.value += 1
    }

    var active: Boolean
        get() = prefs.getBoolean("active", true)
        set(value) {
            prefs.edit().putBoolean("active", value).apply()
            changed()
        }

    // ── Sources ──────────────────────────────────────────────────────

    /** Read codes from incoming SMS. */
    var smsEnabled: Boolean
        get() = prefs.getBoolean("sms_enabled", true)
        set(value) {
            prefs.edit().putBoolean("sms_enabled", value).apply()
            changed()
        }

    /** Apps whose notifications are checked for codes (package names). */
    var sourceApps: Set<String>
        get() = prefs.getStringSet("source_apps", emptySet())!!.toSet()
        set(value) {
            prefs.edit().putStringSet("source_apps", value.toSet()).apply()
            changed()
        }

    /**
     * Apps shown in the source list (ticked or not). Starts with the installed apps from
     * [initial] so the user only has to tick them.
     */
    fun listedApps(initial: () -> List<String>): List<String> {
        if (!prefs.contains("listed_apps")) {
            prefs.edit().putString("listed_apps", JSONArray(initial()).toString()).apply()
        }
        val arr = JSONArray(prefs.getString("listed_apps", "[]"))
        return (0 until arr.length()).map { arr.getString(it) }
    }

    fun setListedApps(apps: List<String>) {
        prefs.edit().putString("listed_apps", JSONArray(apps.distinct()).toString()).apply()
        changed()
    }

    /** When a laptop can't be reached directly, send the encrypted code through its ntfy relay. */
    var relayEnabled: Boolean
        get() = prefs.getBoolean("relay_enabled", true)
        set(value) {
            prefs.edit().putBoolean("relay_enabled", value).apply()
            changed()
        }

    /** Remove the notification that carried a code once a laptop got the code. */
    var dismissAfterSend: Boolean
        get() = prefs.getBoolean("dismiss_after_send", false)
        set(value) {
            prefs.edit().putBoolean("dismiss_after_send", value).apply()
            changed()
        }

    /** When Android last hid a code from one of the source apps (and from which app). */
    val hiddenSeen: Pair<Long, String>?
        get() = prefs.getLong("hidden_at", 0).takeIf { it > 0 }?.let { it to prefs.getString("hidden_app", "")!! }

    fun markHidden(appLabel: String) {
        prefs.edit().putLong("hidden_at", System.currentTimeMillis()).putString("hidden_app", appLabel).apply()
        changed()
    }

    fun clearHidden() {
        prefs.edit().remove("hidden_at").remove("hidden_app").apply()
        changed()
    }

    val phoneName: String
        get() = Settings.Global.getString(context.contentResolver, Settings.Global.DEVICE_NAME)
            ?.takeIf { it.isNotBlank() } ?: Build.MODEL

    @get:Synchronized
    val phoneSecret: ByteArray
        get() {
            prefs.getString("phone_key", null)?.let { return KeyVault.unwrap(it) }
            val (_, secret) = crypto.sodium.boxKeypair()
            prefs.edit().putString("phone_key", KeyVault.wrap(secret)).commit()
            return secret
        }

    val phoneId: String get() = crypto.deviceId(crypto.sodium.publicKeyOf(phoneSecret))

    // ── Laptops ──────────────────────────────────────────────────────

    @Synchronized
    fun laptops(): List<Laptop> {
        val raw = prefs.getString("laptops", "[]") ?: "[]"
        val arr = JSONArray(raw)
        return (0 until arr.length()).map { Laptop.fromJson(arr.getJSONObject(it)) }
    }

    @Synchronized
    private fun saveAll(list: List<Laptop>) {
        prefs.edit().putString("laptops", JSONArray(list.map { it.toJson() }).toString()).commit()
        changed()
    }

    @Synchronized
    fun saveLaptop(laptop: Laptop) = saveAll(laptops().filter { it.id != laptop.id } + laptop)

    @Synchronized
    fun removeLaptop(id: String) = saveAll(laptops().filter { it.id != id })

    @Synchronized
    fun updateLaptop(id: String, change: (Laptop) -> Laptop) {
        saveAll(laptops().map { if (it.id == id) change(it) else it })
    }

    /** One counter for all laptops; only goes up, saved before the code is sent. */
    @Synchronized
    fun nextSeq(): Long {
        val next = prefs.getLong("seq", 0) + 1
        prefs.edit().putLong("seq", next).commit()
        return next
    }
}

/** Wraps the phone's secret key with an AES-256-GCM key that never leaves the Keystore. */
private object KeyVault {
    private const val ALIAS = "otpbridge-key-wrap"

    private fun key(): SecretKey {
        val ks = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (ks.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        val gen = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        gen.init(
            KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build()
        )
        return gen.generateKey()
    }

    fun wrap(plain: ByteArray): String {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, key())
        return Crypto.b64e(cipher.iv + cipher.doFinal(plain))
    }

    fun unwrap(text: String): ByteArray {
        val raw = Crypto.b64d(text)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, raw, 0, 12))
        return cipher.doFinal(raw, 12, raw.size - 12)
    }
}
