package io.github.xxxaria.otpbridge.core

import com.goterl.lazysodium.LazySodiumJava
import com.goterl.lazysodium.SodiumJava

/** libsodium on the laptop's JVM, for tests. The app uses the Android build of the same library. */
object JvmSodium : SodiumApi {
    private val ls = LazySodiumJava(SodiumJava())

    override fun boxKeypair(): Pair<ByteArray, ByteArray> {
        val pk = ByteArray(KEY_SIZE)
        val sk = ByteArray(KEY_SIZE)
        check(ls.cryptoBoxKeypair(pk, sk))
        return pk to sk
    }

    override fun boxSeedKeypair(seed: ByteArray): Pair<ByteArray, ByteArray> {
        val pk = ByteArray(KEY_SIZE)
        val sk = ByteArray(KEY_SIZE)
        check(ls.cryptoBoxSeedKeypair(pk, sk, seed))
        return pk to sk
    }

    override fun publicKeyOf(secretKey: ByteArray): ByteArray {
        val pk = ByteArray(KEY_SIZE)
        check(ls.cryptoScalarMultBase(pk, secretKey))
        return pk
    }

    override fun boxEasy(message: ByteArray, nonce: ByteArray, publicKey: ByteArray, secretKey: ByteArray): ByteArray {
        val out = ByteArray(message.size + MAC_SIZE)
        check(ls.cryptoBoxEasy(out, message, message.size.toLong(), nonce, publicKey, secretKey))
        return out
    }

    override fun boxOpenEasy(cipherText: ByteArray, nonce: ByteArray, publicKey: ByteArray, secretKey: ByteArray): ByteArray? {
        if (cipherText.size < MAC_SIZE) return null
        val out = ByteArray(cipherText.size - MAC_SIZE)
        return if (ls.cryptoBoxOpenEasy(out, cipherText, cipherText.size.toLong(), nonce, publicKey, secretKey)) out else null
    }

    override fun genericHash(input: ByteArray, outLength: Int): ByteArray {
        val out = ByteArray(outLength)
        check(ls.cryptoGenericHash(out, outLength, input, input.size.toLong(), null, 0))
        return out
    }

    override fun randomBytes(count: Int): ByteArray = ls.randomBytesBuf(count)
}
