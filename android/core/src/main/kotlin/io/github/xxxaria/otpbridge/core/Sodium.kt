package io.github.xxxaria.otpbridge.core

/**
 * The few libsodium functions OTP Bridge needs. The app implements this with
 * lazysodium-android, the tests with lazysodium-java: the same C library underneath.
 * No home-made cryptography anywhere.
 */
interface SodiumApi {
    /** `crypto_box_keypair`: returns (publicKey, secretKey). */
    fun boxKeypair(): Pair<ByteArray, ByteArray>

    /** `crypto_box_seed_keypair`: deterministic, used only by tests. */
    fun boxSeedKeypair(seed: ByteArray): Pair<ByteArray, ByteArray>

    /** `crypto_scalarmult_base`: the public key that belongs to a secret key. */
    fun publicKeyOf(secretKey: ByteArray): ByteArray

    /** `crypto_box_easy`: returns MAC(16) ‖ ciphertext. */
    fun boxEasy(message: ByteArray, nonce: ByteArray, publicKey: ByteArray, secretKey: ByteArray): ByteArray

    /** `crypto_box_open_easy`: null if the message is forged or damaged. */
    fun boxOpenEasy(cipherText: ByteArray, nonce: ByteArray, publicKey: ByteArray, secretKey: ByteArray): ByteArray?

    /** `crypto_generichash` (BLAKE2b, unkeyed) with the given output length. */
    fun genericHash(input: ByteArray, outLength: Int): ByteArray

    /** `randombytes_buf`. */
    fun randomBytes(count: Int): ByteArray
}

const val KEY_SIZE = 32
const val NONCE_SIZE = 24
const val MAC_SIZE = 16
