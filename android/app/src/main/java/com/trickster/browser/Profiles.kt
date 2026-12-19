package com.trickster.browser

import android.content.Context
import android.util.AtomicFile
import org.json.JSONObject
import org.mozilla.geckoview.Autocomplete
import java.io.File
import java.security.SecureRandom
import java.time.Instant
import java.util.UUID

/** A proxy as the app uses it. The password is kept encrypted, never in the profile file. */
class Proxy(val type: String, val host: String, val port: Int, val username: String, val password: String) {
    companion object {
        /** A message to show, or null when the details can be used. */
        fun problem(type: String, host: String, port: Int, username: String, password: String): String? = when {
            type != "http" && type != "socks5" -> "Choose HTTP or SOCKS5."
            !Regex("[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?").matches(host) -> "Enter only the proxy's host, such as proxy.example.com."
            port !in 1..65535 -> "The port must be between 1 and 65535."
            type == "socks5" && (username.isNotEmpty() || password.isNotEmpty()) ->
                "SOCKS5 proxies with a login don't work on Android. Use HTTP instead."
            else -> null
        }
    }
}

class Profile(val json: JSONObject) {
    val id: String get() = json.getString("id")
    val name: String get() = json.optString("name", "Profile")
    val group: String get() = json.optString("group", "")
    /** The NO. shown in the list. Account profiles keep the one from Trickster 2. */
    var number: Int = json.optInt("number", 0)
    val client: String get() = json.optString("client", "")
    /** Its name in the Trickster account, or null for a profile made on this phone. */
    val cloudId: String? get() = json.optString("cloud_id", "").ifEmpty { null }
    val startUrl: String get() = json.optString("start_url", "")
    val notes: String get() = json.optString("notes", "")
    val pinned: Boolean get() = json.optBoolean("pinned", false)
    /** Used before, but not for two weeks. Websites often sign out accounts that go quiet. */
    val needsAttention: Boolean get() = lastOpened > 0 && System.currentTimeMillis() - lastOpened > 14 * 86_400_000L
    val lastOpened: Long get() = json.optLong("last_opened", 0)
}

/** Profiles saved on this phone, one folder each, in the format shared with Trickster 3 for Windows. */
class Profiles(private val context: Context) {
    private val root = File(context.filesDir, "trickster-profiles").apply { mkdirs() }

    fun list(): List<Profile> = (root.listFiles { f -> f.isDirectory } ?: emptyArray()).mapNotNull { read(File(it, "profile.json")) }
        .let { found ->
            val (cloud, local) = found.partition { it.cloudId != null }
            // Profiles made on this phone are numbered after the account's, oldest first.
            val last = cloud.maxOfOrNull { it.number } ?: 0
            local.sortedBy { it.json.optString("created_at") }.forEachIndexed { i, p -> p.number = last + i + 1 }
            found.sortedBy { it.number }
        }

    fun find(id: String): Profile? = if (ID.matches(id)) read(File(File(root, id), "profile.json")) else null

    private fun read(f: File): Profile? = try {
        Profile(JSONObject(String(AtomicFile(f).readFully()))).takeIf { ID.matches(it.id) }
    } catch (e: Exception) { null }

    fun create(name: String): Profile = createWithId(newId(), name)

    fun exportConfig(id: String): JSONObject {
        val source = find(id) ?: error("Profile not found.")
        val o = JSONObject(source.json.toString())
        require(o.optJSONObject("settings")?.optBoolean("temporary", false) != true) {
            "Temporary private profiles cannot be exported."
        }
        arrayOf("cloud_id", "number", "last_opened", "logins_offered", "cloud_stamp").forEach { o.remove(it) }
        o.put("sync", JSONObject().put("enabled", false).put("revision", 0).put("last_synced_at", JSONObject.NULL))
        o.optJSONObject("settings")?.optJSONObject("proxy")?.remove("password_ref")
        val platforms = o.optJSONObject("platform_fingerprints")
        arrayOf("windows", "macos", "android", "ios").forEach { platform ->
            platforms?.optJSONObject(platform)?.optJSONObject("settings")?.optJSONObject("proxy")?.remove("password_ref")
        }
        return o
    }

    fun restoreJson(source: JSONObject, preserveId: Boolean = false): Profile {
        val o = JSONObject(source.toString())
        val requestedId = o.optString("id", "")
        val validId = requestedId.matches(Regex("[a-zA-Z0-9_-]{1,80}"))
        val canPreserve = preserveId && validId && !File(root, requestedId).exists()
        o.put("id", if (canPreserve) requestedId else newId())
            .put("created_at", Instant.now().toString()).put("updated_at", Instant.now().toString())
        o.put("sync", JSONObject().put("enabled", false).put("revision", 0).put("last_synced_at", JSONObject.NULL))
        arrayOf("cloud_id", "number", "last_opened", "logins_offered", "cloud_stamp").forEach { o.remove(it) }
        o.optJSONObject("settings")?.put("temporary", false)?.optJSONObject("proxy")?.remove("password_ref")
        val platforms = o.optJSONObject("platform_fingerprints")
        arrayOf("windows", "macos", "android", "ios").forEach { platform ->
            platforms?.optJSONObject(platform)?.optJSONObject("settings")?.optJSONObject("proxy")?.remove("password_ref")
        }
        if (o.optInt("schema_version") != 2 || o.optString("engine") != "gecko") {
            // Keep the complete T2 document and map its known values to the detected platform.
            val legacy = JSONObject(source.toString())
            val fp = legacy.optJSONObject("fingerprint") ?: legacy.optJSONObject("fingerprint_config") ?: legacy.optJSONObject("device") ?: legacy
            val platformText = fp.optString("device_platform", fp.optString("platform", legacy.optString("platform", "windows"))).lowercase()
            val platform = when { "android" in platformText -> "android"; "ios" in platformText || "iphone" in platformText -> "ios"; "mac" in platformText -> "macos"; else -> "windows" }
            val deviceClass = fp.optString("device_class", if (platform == "android" || platform == "ios") "phone" else "desktop")
            val targetSettings = JSONObject()
            val screen = fp.optJSONObject("screen") ?: fp.optJSONObject("viewport")
            if (screen != null) targetSettings.put("screen", JSONObject().put("width", screen.optInt("width", 1280)).put("height", screen.optInt("height", 800)).put("device_scale_factor", screen.optDouble("device_scale_factor", 1.0)).put("touch", screen.optBoolean("touch", platform == "android" || platform == "ios")).put("mobile", screen.optBoolean("mobile", platform == "android" || platform == "ios")))
            listOf("user_agent", "locale", "timezone_id", "geolocation", "accept_languages").forEach { key -> copyIfPresent(fp, targetSettings, key, key) }
            val hardware = JSONObject()
            copyIfPresent(fp, hardware, "hardware_concurrency", "hardware_concurrency")
            copyIfPresent(fp, hardware, "device_memory", "device_memory_gb")
            if (hardware.length() > 0) targetSettings.put("hardware", hardware)
            val targetFingerprint = JSONObject()
            listOf("platform", "webgl_vendor", "webgl_renderer", "fonts", "canvas_seed", "audio_seed", "canvas_mode", "audio_mode").forEach { key -> copyIfPresent(fp, targetFingerprint, key, key) }
            targetFingerprint.put("device_platform", platform).put("device_class", deviceClass).put("device_model", fp.optString("device_model", fp.optString("label", legacy.optString("profile_id", "Imported T2 device"))))
            val platformRecords = o.optJSONObject("platform_fingerprints") ?: JSONObject().also { o.put("platform_fingerprints", it) }
            platformRecords.put(platform, JSONObject().put("settings", targetSettings).put("fingerprint", targetFingerprint).put("imported_from", "trickster2"))
            o.put("legacy_trickster2", legacy)
            o.put("schema_version", 2).put("engine", "gecko")
            if (!o.has("settings")) o.put("settings", JSONObject().put("accept_languages", "en-US,en").put("private_browsing", false).put("proxy", JSONObject.NULL))
            if (!o.has("fingerprint")) o.put("fingerprint", JSONObject().put("canvas_mode", "native").put("audio_mode", "native").put("webrtc_policy", "disable_non_proxied_udp"))
            if (!o.has("privacy")) o.put("privacy", JSONObject().put("block_trackers", true).put("block_third_party_cookies", true))
            if (!o.has("created_at")) o.put("created_at", Instant.now().toString())
            if (!o.has("name")) o.put("name", "Imported Trickster 2 profile")
        }
        require(o.optInt("schema_version") == 2 && o.optString("engine") == "gecko") { "This profile uses an unsupported format." }
        write(o)
        return Profile(o)    }

    fun createWithId(id: String, name: String): Profile {
        val now = Instant.now().toString()
        val o = JSONObject().put("schema_version", 2).put("id", id).put("name", clean(name)).put("group", "General")
             .put("engine", "gecko").put("created_at", now).put("updated_at", now)
            .put("platform_fingerprints", JSONObject())
            .put("settings", JSONObject().put("accept_languages", "en-US,en").put("private_browsing", false).put("proxy", JSONObject.NULL))
            .put("fingerprint", JSONObject().put("canvas_mode", "native").put("audio_mode", "native").put("webrtc_policy", "disable_non_proxied_udp"))
            .put("privacy", JSONObject().put("block_trackers", true).put("block_third_party_cookies", true))
        write(o); return Profile(o)
    }

    /** Copies the settings. The copy starts signed out, with its own empty storage. */
    fun duplicate(id: String): Profile {
        val from = find(id) ?: error("That profile is gone.")
        val proxy = proxy(from)
        val now = Instant.now().toString()
        val o = JSONObject(from.json.toString()).put("id", newId()).put("name", (from.name + " copy").take(120))
            .put("created_at", now).put("updated_at", now)
        o.remove("last_opened"); o.remove("number"); o.remove("cloud_id"); o.remove("logins_offered")
        o.put("sync", JSONObject().put("enabled", false).put("revision", 0).put("last_synced_at", JSONObject.NULL))
        o.optJSONObject("settings")?.put("temporary", false)
        val random = SecureRandom()
        refreshFingerprintSeeds(o.optJSONObject("fingerprint"), random)
        val platformFingerprints = o.optJSONObject("platform_fingerprints")
        arrayOf("windows", "macos", "android", "ios").forEach { platform ->
            refreshFingerprintSeeds(platformFingerprints?.optJSONObject(platform)?.optJSONObject("fingerprint"), random)
        }
        write(o)
        return Profile(o).also { setProxy(it.id, proxy) }
    }

    fun edit(id: String, change: (JSONObject) -> Unit) {
        val p = find(id) ?: error("That profile is gone.")
        change(p.json); p.json.put("updated_at", Instant.now().toString()); write(p.json)
    }

    fun rename(id: String, name: String) = clean(name).let { n -> edit(id) { it.put("name", n) } }

    /** Only call when the profile is closed. */
    fun cleanupTemporary() {
        list().filter { it.json.optJSONObject("settings")?.optBoolean("temporary", false) == true }
            .forEach { delete(it.id) }
    }

    fun delete(id: String) {
        require(ID.matches(id))
        File(root, id).deleteRecursively()
        File(context.filesDir, "gecko/$id").deleteRecursively()
        context.dataDir.listFiles { f -> f.isDirectory && f.name == "app_webview_$id" }?.forEach { it.deleteRecursively() }
        PasswordStore(context, id).erase(); secrets(id).erase()
        context.deleteSharedPreferences("trickster_browser_library_$id")
        SiteRoutes(context).forget(id)
    }

    private fun secrets(id: String) = PasswordStore(context, "proxy_$id")

    fun proxy(p: Profile): Proxy? {
        val o = p.json.optJSONObject("settings")?.optJSONObject("proxy") ?: return null
        val saved = secrets(p.id).all().firstOrNull()
        return Proxy(o.optString("type"), o.optString("host"), o.optInt("port"), if (o.isNull("username")) "" else o.optString("username"), saved?.password ?: "")
    }

    fun setProxy(id: String, proxy: Proxy?) {
        secrets(id).erase()
        if (proxy != null && proxy.password.isNotEmpty()) secrets(id).save(
            Autocomplete.LoginEntry.Builder().origin("https://proxy.invalid").username(proxy.username).password(proxy.password).build())
        edit(id) { o ->
            val settings = o.optJSONObject("settings") ?: JSONObject().also { o.put("settings", it) }
            settings.put("proxy", if (proxy == null) JSONObject.NULL else JSONObject().put("type", proxy.type).put("host", proxy.host)
                .put("port", proxy.port).put("username", proxy.username.ifEmpty { null } ?: JSONObject.NULL)
                .put("password_ref", if (proxy.password.isEmpty()) JSONObject.NULL else "android-keystore"))
        }
    }

    private fun copyIfPresent(from: JSONObject, to: JSONObject, sourceKey: String, targetKey: String) {
        if (from.has(sourceKey) && !from.isNull(sourceKey)) to.put(targetKey, from.get(sourceKey))
    }
    private fun refreshFingerprintSeeds(fingerprint: JSONObject?, random: SecureRandom) {
        if (fingerprint == null || !fingerprint.has("canvas_seed")) return
        val seed = random.nextInt(Int.MAX_VALUE - 1) + 1
        fingerprint.put("canvas_seed", seed)
            .put("audio_seed", (seed.toLong() * 1103515245L + 12345L).rem(2_000_000_000L).toInt())
    }

    private fun write(o: JSONObject) {
        val f = AtomicFile(File(File(root, o.getString("id")).apply { mkdirs() }, "profile.json"))
        val out = f.startWrite()
        try { out.write(o.toString(2).toByteArray()); f.finishWrite(out) } catch (e: Exception) { f.failWrite(out); throw e }
    }

    private fun clean(name: String) = name.trim().take(120).ifEmpty { error("Give the profile a name.") }
    private fun newId() = UUID.randomUUID().toString().replace("-", "").take(12)

    private companion object { val ID = Regex("[A-Za-z0-9_]{1,80}") }
}
