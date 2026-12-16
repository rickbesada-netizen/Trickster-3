package com.trickster.browser

import android.content.Context
import org.json.JSONObject
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.File
import java.util.zip.ZipEntry
import java.util.zip.ZipInputStream
import java.util.zip.ZipOutputStream

/** Complete, password-encrypted backup of one closed Android Gecko profile. */
object FullProfileBackup {
    private const val MAX_ARCHIVE_BYTES = 512L * 1024L * 1024L

    fun create(context: Context, profiles: Profiles, profileId: String, password: String): ByteArray {
        val profile = profiles.find(profileId) ?: error("That profile no longer exists.")
        val root = File(context.filesDir, "gecko/$profileId")
        check(!root.exists() || !(root.listFiles()?.any { it.name in setOf("parent.lock", ".parentlock", "lock") } ?: false)) {
            "Close this profile before backing it up."
        }
        val buffer = ByteArrayOutputStream()
        ZipOutputStream(buffer).use { zip ->
            fun add(name: String, bytes: ByteArray) {
                zip.putNextEntry(ZipEntry(name)); zip.write(bytes); zip.closeEntry()
            }
            add("profile.json", profile.json.toString(2).toByteArray(Charsets.UTF_8))
            add("browser-library.json", BrowserLibrary(context, profileId).exportText().toByteArray(Charsets.UTF_8))
            add("saved-logins.json", PasswordStore(context, profileId).exportText().toByteArray(Charsets.UTF_8))
            add("proxy-logins.json", PasswordStore(context, "proxy_$profileId").exportText().toByteArray(Charsets.UTF_8))
            if (root.exists()) root.walkTopDown().filter { it.isFile && it.name !in setOf("parent.lock", ".parentlock", "lock") }.forEach { file ->
                add("gecko/" + file.relativeTo(root).path.replace(File.separatorChar, '/'), file.readBytes())
            }
        }
        check(buffer.size().toLong() <= MAX_ARCHIVE_BYTES) { "This profile is too large to back up on this device." }
        return Backup.lockBytes(buffer.toByteArray(), password)
    }

    fun restore(context: Context, profiles: Profiles, encrypted: ByteArray, password: String): Profile {
        require(encrypted.size.toLong() <= MAX_ARCHIVE_BYTES + 1024L * 1024L) { "This backup is too large to restore on this device." }
        val archive = Backup.unlockBytes(encrypted, password)
        require(archive.size.toLong() <= MAX_ARCHIVE_BYTES) { "This backup is too large to restore on this device." }
        val files = LinkedHashMap<String, ByteArray>()
        ZipInputStream(ByteArrayInputStream(archive)).use { zip ->
            var total = 0L
            while (true) {
                val entry = zip.nextEntry ?: break
                val name = entry.name
                val parts = name.split("/")
                require(!entry.isDirectory && name.isNotBlank() && !name.startsWith("/") &&
                    !name.contains("\\") && parts.none { it == ".." || it.isBlank() }) {
                    "The backup contains an unsafe file path."
                }
                val out = ByteArrayOutputStream()
                val chunk = ByteArray(64 * 1024)
                while (true) {
                    val count = zip.read(chunk)
                    if (count < 0) break
                    total += count
                    require(total <= MAX_ARCHIVE_BYTES) { "This backup expands beyond the allowed size." }
                    out.write(chunk, 0, count)
                }
                files[name] = out.toByteArray()
                zip.closeEntry()
            }
        }
        val profileJson = files["profile.json"] ?: error("The backup has no profile configuration.")
        val restored = profiles.restoreJson(JSONObject(String(profileJson, Charsets.UTF_8)))
        val id = restored.id
        try {
            val gecko = File(context.filesDir, "gecko/$id")
            files.filterKeys { it.startsWith("gecko/") }.forEach { (name, bytes) ->
                val relative = name.removePrefix("gecko/")
                val target = File(gecko, relative)
                require(target.canonicalPath.startsWith(gecko.canonicalPath + File.separator)) { "Unsafe browser-data path." }
                target.parentFile?.mkdirs()
                target.writeBytes(bytes)
            }
            files["browser-library.json"]?.let { BrowserLibrary(context, id).importText(String(it, Charsets.UTF_8)) }
            files["saved-logins.json"]?.let { PasswordStore(context, id).importText(String(it, Charsets.UTF_8)) }
            files["proxy-logins.json"]?.let { PasswordStore(context, "proxy_$id").importText(String(it, Charsets.UTF_8)) }
            return restored
        } catch (e: Exception) {
            profiles.delete(id)
            throw e
        }
    }
}
