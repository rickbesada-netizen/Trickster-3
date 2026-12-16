package com.trickster.browser

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.security.MessageDigest

/** Copies profiles from the Trickster account onto this phone. Never removes anything from either side. */
class CloudSync(private val context: Context, private val profiles: Profiles) {
    private val prefs = context.getSharedPreferences("trickster_cloud_copy", Context.MODE_PRIVATE)

    class Result(val added: Int, val updated: Int, val total: Int)

    fun run(): Result {
        val org = Cloud.orgId ?: throw CloudError("Sign in first.")
        var added = 0; var updated = 0
        val rows = Cloud.profiles()
        // The same NO. as Trickster 2, which counts profiles in plain name order.
        val order = rows.map { it.getString("profile_id") }.sorted().withIndex().associate { (i, n) -> n to i + 1 }
        for (row in rows) {
            val name = row.getString("profile_id")
            val id = localId(org, name)
            if (prefs.getBoolean("removed_$id", false)) continue      // you deleted this copy from the phone
            val config = row.optJSONObject("config") ?: JSONObject()
            val proxy = proxyOf(row.optJSONObject("proxy"))
            val client = config.optString("client"); val start = config.optString("start_url"); val group = config.optString("group")
            // Only touch the phone's copy when the account's version changed, so edits made here are kept.
            val stamp = hash(listOf(name, client, start, group, proxy?.run { "$type|$host|$port|$username|$password" }).joinToString("\u0001"))
            val have = profiles.find(id)
            val number = order.getValue(name)
            if (have != null && have.number != number) profiles.edit(id) { it.put("number", number) }
            if (have != null && prefs.getString("stamp_$id", "") == stamp) continue
            if (have == null) profiles.createWithId(id, name)
            profiles.setProxy(id, proxy)
            profiles.edit(id) {
                it.put("number", number); it.put("cloud_id", name); it.put("name", name.take(120)); it.put("group", group.ifBlank { "General" })
                it.put("client", client); it.put("start_url", start.takeIf { u -> u.startsWith("http://") || u.startsWith("https://") } ?: "")
            }
            prefs.edit().putString("stamp_$id", stamp).apply()
            if (have == null) added++ else updated++
        }
        return Result(added, updated, rows.size)
    }

    fun forget(id: String) { prefs.edit().putBoolean("removed_$id", true).remove("stamp_$id").commit() }

    companion object {
        private fun hash(s: String) = MessageDigest.getInstance("SHA-256").digest(s.toByteArray()).joinToString("") { "%02x".format(it) }
        fun localId(org: String, name: String) = "cloud_" + hash("$org/$name").take(32)

        /** Anything that isn't understood is kept as an unusable proxy, so the profile refuses to open instead of going without one. */
        fun proxyOf(o: JSONObject?): Proxy? {
            val server = o?.optString("server").orEmpty().trim()
            if (server.isEmpty() || "your-proxy-host" in server) return null
            val scheme = server.substringBefore("://", "http").lowercase()
            val type = when (scheme) { "http", "https" -> "http"; "socks5", "socks5h", "socks" -> "socks5"; else -> scheme }
            val address = server.substringAfter("://").trimEnd('/')
            val port = if (':' in address) address.substringAfterLast(':').toIntOrNull() ?: 0 else 8080
            fun text(k: String) = if (o!!.isNull(k)) "" else o.optString(k)
            return Proxy(type, address.substringBeforeLast(':'), port, text("username"), text("password"))
        }

        /** Logins wait here between the two app processes, and are deleted as soon as they are read. */
        private fun waiting(c: Context, id: String) = File(c.noBackupFilesDir, "logins_$id.json")
        fun hand(c: Context, id: String, cookies: JSONArray) = waiting(c, id).writeText(cookies.toString())
        fun take(c: Context, id: String): JSONArray? {
            val f = waiting(c, id); if (!f.exists()) return null
            return try { JSONArray(f.readText()) } catch (e: Exception) { null } finally { f.delete() }
        }

        /** Trickster 2's saved form, changed into what the browser's cookie store accepts. */
        fun forBrowser(cookies: JSONArray): JSONArray {
            val list = JSONArray()
            for (i in 0 until cookies.length()) {
                val o = cookies.optJSONObject(i) ?: continue
                val domain = o.optString("domain", ""); if (domain.isBlank()) continue
                val path = o.optString("path", "/"); val name = o.optString("name")
                val secure = o.optBoolean("secure", false) || name.startsWith("__Secure-") || name.startsWith("__Host-")
                val j = JSONObject().put("url", (if (secure) "https://" else "http://") + domain.trimStart('.') + path)
                    .put("name", name).put("value", o.optString("value", "")).put("path", path)
                    .put("secure", secure).put("httpOnly", o.optBoolean("httpOnly", false))
                if (domain.startsWith(".")) j.put("domain", domain)
                when (o.optString("sameSite", "")) { "Lax" -> j.put("sameSite", "lax"); "Strict" -> j.put("sameSite", "strict"); "None" -> j.put("sameSite", "no_restriction") }
                val exp = o.optDouble("expires", -1.0); if (exp > 0) j.put("expirationDate", exp)
                list.put(j)
            }
            return list
        }
    }
}
