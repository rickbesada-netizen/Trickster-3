package com.trickster.browser

import android.app.Activity
import android.app.AlertDialog
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import kotlin.concurrent.thread

/** Looks for a newer published build. Checks quietly when the app opens, or when you ask. */
object Updates {
    private const val BASE = "https://github.com/rickbesada-netizen/Trickster-3/releases/download/android/"
    private var lastCheck = 0L

    fun check(a: Activity, asked: Boolean) {
        val now = android.os.SystemClock.elapsedRealtime()
        if (!asked && lastCheck != 0L && now - lastCheck < 6 * 3_600_000L) return
        lastCheck = now
        thread {
            val latest = try {
                val c = (URL(BASE + "version.json").openConnection() as HttpURLConnection).apply {
                    connectTimeout = 8000; readTimeout = 8000; useCaches = false; setRequestProperty("User-Agent", "Trickster")
                }
                try { JSONObject(c.inputStream.bufferedReader().use { it.readText() }).getInt("build") } finally { c.disconnect() }
            } catch (e: Exception) { lastCheck = 0L; null }
            a.runOnUiThread {
                if (a.isFinishing || a.isDestroyed) return@runOnUiThread
                val box = AlertDialog.Builder(a)
                when {
                    latest != null && latest > BuildConfig.VERSION_CODE -> box.setTitle("Update available")
                        .setMessage("You have build ${BuildConfig.VERSION_CODE}. Build $latest is ready.")
                        .setPositiveButton("Update now") { _, _ -> AppUpdate.start(a, BASE + "Trickster-3-Android.apk", latest, required = false) }
                        .setNegativeButton("Later", null).show()
                    asked && latest == null -> box.setTitle("Couldn't check for updates").setMessage("Check your connection and try again.").setPositiveButton("OK", null).show()
                    asked -> box.setTitle("You're up to date").setMessage("Build ${BuildConfig.VERSION_CODE} is the newest.").setPositiveButton("OK", null).show()
                }
            }
        }
    }
}
