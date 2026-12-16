package com.trickster.browser

import java.security.SecureRandom
import javax.crypto.Cipher
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.PBEKeySpec
import javax.crypto.spec.SecretKeySpec

/** Password-protected backup file: header, salt (16 bytes), nonce (12 bytes), then AES-256-GCM data. */
object Backup {
    private val HEADER = "TRKBK1".toByteArray()
    private const val ROUNDS = 600_000
    const val MIN_PASSWORD = 8

    class BadBackup(message: String) : Exception(message)

    private fun cipher(mode: Int, password: String, salt: ByteArray, nonce: ByteArray): Cipher {
        val spec = PBEKeySpec(password.toCharArray(), salt, ROUNDS, 256)
        val key = try {
            SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).encoded
        } finally {
            spec.clearPassword()
        }
        return Cipher.getInstance("AES/GCM/NoPadding").apply {
            init(mode, SecretKeySpec(key, "AES"), GCMParameterSpec(128, nonce)); updateAAD(HEADER)
        }
    }

    fun lock(text: String, password: String): ByteArray = lockBytes(text.toByteArray(), password)

    fun lockBytes(data: ByteArray, password: String): ByteArray {
        require(password.length >= MIN_PASSWORD) { "Use at least $MIN_PASSWORD characters for a backup password." }
        val salt = ByteArray(16).also { SecureRandom().nextBytes(it) }
        val nonce = ByteArray(12).also { SecureRandom().nextBytes(it) }
        return HEADER + salt + nonce + cipher(Cipher.ENCRYPT_MODE, password, salt, nonce).doFinal(data)
    }

    fun unlock(file: ByteArray, password: String): String = String(unlockBytes(file, password))

    fun unlockBytes(file: ByteArray, password: String): ByteArray {
        val start = HEADER.size
        if (file.size < start + 44 || !file.copyOf(start).contentEquals(HEADER)) throw BadBackup("This isn't a Trickster backup file.")
        val salt = file.copyOfRange(start, start + 16); val nonce = file.copyOfRange(start + 16, start + 28)
        return try {
            cipher(Cipher.DECRYPT_MODE, password, salt, nonce).doFinal(file, start + 28, file.size - start - 28)
        } catch (e: java.security.GeneralSecurityException) {
            throw BadBackup("Wrong password, or the file is damaged.")
        }
    }
}
