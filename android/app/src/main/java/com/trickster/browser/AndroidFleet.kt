package com.trickster.browser

import android.content.Context
import android.os.Build
import android.util.DisplayMetrics
import android.view.Gravity
import android.widget.LinearLayout
import android.widget.TextView
import androidx.appcompat.app.AlertDialog
import org.json.JSONObject
import java.util.UUID

/**
 * Android-side device inventory view.
 *
 * Registration is deliberately local until the authenticated pairing protocol is
 * implemented. A local record must never be presented as an online/paired device.
 */
object AndroidFleet {
    private const val PREFS = "trickster_android_fleet"
    private const val DEVICE_ID = "device_id"
    private const val REGISTERED = "registered"

    fun show(context: Context, profiles: Profiles) {
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val id = prefs.getString(DEVICE_ID, null) ?: UUID.randomUUID().toString().also {
            prefs.edit().putString(DEVICE_ID, it).apply()
        }
        val registered = prefs.getBoolean(REGISTERED, false)
        val androidProfiles = profiles.list().count { profile ->
            profile.json.optJSONObject("platform_fingerprints")
                ?.optJSONObject("android") != null
        }
        val metrics = context.resources.displayMetrics
        val density = metrics.density.takeIf { it > 0f } ?: 1f
        val width = (metrics.widthPixels / density).toInt()
        val height = (metrics.heightPixels / density).toInt()
        val text = buildString {
            appendLine("DEVICE")
            appendLine("Name: ${Build.MANUFACTURER} ${Build.MODEL}".trim())
            appendLine("Android: ${Build.VERSION.RELEASE} (API ${Build.VERSION.SDK_INT})")
            appendLine("Security patch: ${Build.VERSION.SECURITY_PATCH}")
            appendLine("Screen: ${width} × ${height} dp")
            appendLine("ABIs: ${Build.SUPPORTED_ABIS.take(4).joinToString()}")
            appendLine()
            appendLine("TRICKSTER")
            appendLine("Build: ${BuildConfig.VERSION_CODE}")
            appendLine("Browser engine: GeckoView")
            appendLine("Profiles on this phone: ${profiles.list().size}")
            appendLine("Profiles with Android-specific settings: $androidProfiles")
            appendLine()
            appendLine("FLEET STATUS")
            appendLine("Local inventory: ${if (registered) "Registered on this phone" else "Not registered"}")
            appendLine("Connection: Not paired")
            appendLine("Remote control: Not available")
            appendLine()
            appendLine("Device ID")
            appendLine(id)
            appendLine()
            append("Registration currently saves an inventory record on this phone only. ")
            append("It does not connect this device to Windows/macOS or enable remote commands. ")
            append("Secure pairing and live online status will be added only with authenticated server support.")
        }
        val body = TextView(context).apply {
            this.text = text
            textSize = 14f
            setTextColor(Ui.TEXT)
            setPadding(Ui.dp(context, 20), Ui.dp(context, 12), Ui.dp(context, 20), Ui.dp(context, 12))
            gravity = Gravity.START
        }
        val container = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            addView(body)
        }
        val dialog = AlertDialog.Builder(context)
            .setTitle("Device & fleet")
            .setView(container)
            .setPositiveButton(if (registered) "Refresh" else "Register this phone", null)
            .setNeutralButton(if (registered) "Unregister" else "Close", null)
            .setNegativeButton("Close", null)
            .create()
        dialog.setOnShowListener {
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                if (!prefs.getBoolean(REGISTERED, false)) {
                    prefs.edit().putBoolean(REGISTERED, true)
                        .putString("registered_at", java.time.Instant.now().toString()).apply()
                    dialog.dismiss()
                    show(context, profiles)
                } else {
                    dialog.dismiss()
                    show(context, profiles)
                }
            }
            dialog.getButton(AlertDialog.BUTTON_NEUTRAL).setOnClickListener {
                if (prefs.getBoolean(REGISTERED, false)) {
                    prefs.edit().putBoolean(REGISTERED, false).remove("registered_at").apply()
                    dialog.dismiss()
                    show(context, profiles)
                } else dialog.dismiss()
            }
        }
        dialog.show()
    }
}
