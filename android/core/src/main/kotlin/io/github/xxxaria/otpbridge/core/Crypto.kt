package io.github.xxxaria.otpbridge.core

import java.util.Base64

/** Helpers on top of [SodiumApi]. Mirrors laptop/src/otp_bridge/crypto.py. */
class Crypto(val sodium: SodiumApi) {

    fun hash(vararg parts: ByteArray, size: Int = 32): ByteArray {
        val total = parts.sumOf { it.size }
        val joined = ByteArray(total)
        var offset = 0
        for (p in parts) {
            p.copyInto(joined, offset)
            offset += p.size
        }
        return sodium.genericHash(joined, size)
    }

    /** 16 hex characters of BLAKE2b-64("otp-bridge/v1/id" ‖ public key). */
    fun deviceId(publicKey: ByteArray): String =
        hash("otp-bridge/v1/id".toByteArray(), publicKey, size = 8).toHex()

    /** Encrypt + authenticate. Returns (nonce, MAC ‖ ciphertext). */
    fun seal(senderSecret: ByteArray, recipientPublic: ByteArray, plaintext: ByteArray,
             nonce: ByteArray = sodium.randomBytes(NONCE_SIZE)): Pair<ByteArray, ByteArray> {
        require(nonce.size == NONCE_SIZE)
        return nonce to sodium.boxEasy(plaintext, nonce, recipientPublic, senderSecret)
    }

    /** Throws [ProtocolException] if the box was not made by the expected sender. */
    fun open(recipientSecret: ByteArray, senderPublic: ByteArray, nonce: ByteArray, cipherText: ByteArray): ByteArray {
        if (nonce.size != NONCE_SIZE || cipherText.size < MAC_SIZE) throw ProtocolException("malformed")
        return sodium.boxOpenEasy(cipherText, nonce, senderPublic, recipientSecret)
            ?: throw ProtocolException("rejected")
    }

    companion object {
        private val encoder = Base64.getUrlEncoder().withoutPadding()
        private val decoder = Base64.getUrlDecoder()

        /** URL-safe base64 without padding. */
        fun b64e(data: ByteArray): String = encoder.encodeToString(data)

        fun b64d(text: String?, size: Int? = null): ByteArray {
            if (text == null || text.length > 8192) throw ProtocolException("malformed")
            val data = try {
                decoder.decode(text)
            } catch (e: IllegalArgumentException) {
                throw ProtocolException("malformed")
            }
            if (size != null && data.size != size) throw ProtocolException("malformed")
            return data
        }
    }
}

fun ByteArray.toHex(): String = joinToString("") { "%02x".format(it) }

/** A refused or malformed message. [reason] matches the laptop's error words. */
class ProtocolException(val reason: String, message: String = reason) : Exception(message)
