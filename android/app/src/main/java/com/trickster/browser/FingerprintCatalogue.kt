package com.trickster.browser

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.security.SecureRandom

/** Reads the same migrated device catalogue used by the Windows build. */
object FingerprintCatalogue {
    private fun root(context: Context): JSONObject =
        JSONObject(context.assets.open("device-catalogue.json").bufferedReader().use { it.readText() })

    fun androidDevices(context: Context): List<Pair<String, JSONObject>> {
        val android = root(context).getJSONObject("platforms").getJSONObject("android")
        val result = ArrayList<Pair<String, JSONObject>>()
        val phones = android.getJSONArray("phones")
        for (i in 0 until phones.length()) result.add("phone" to phones.getJSONObject(i))
        val tablets = android.getJSONArray("tablets")
        for (i in 0 until tablets.length()) result.add("tablet" to tablets.getJSONObject(i))
        return result
    }

    fun locales(context: Context): List<JSONObject> {
        val source = root(context).getJSONArray("locales")
        return (0 until source.length()).map { source.getJSONObject(it) }
    }

    fun apply(context: Context, profiles: Profiles, profileId: String, deviceClass: String,
              modelLabel: String, localeLabel: String) {
        val device = androidDevices(context).firstOrNull {
            it.first == deviceClass && it.second.optString("label") == modelLabel
        }?.second ?: error("That Android device preset is not in the catalogue.")
        val locale = locales(context).firstOrNull { it.optString("label") == localeLabel }
            ?: error("That locale preset is not in the catalogue.")
        val seed = SecureRandom().nextInt(Int.MAX_VALUE - 1) + 1

        profiles.edit(profileId) { profile ->
            val allPlatforms = profile.optJSONObject("platform_fingerprints")
                ?: JSONObject().also { profile.put("platform_fingerprints", it) }
            val platformConfig = allPlatforms.optJSONObject("android")
                ?: JSONObject().also { allPlatforms.put("android", it) }
            val settings = platformConfig.optJSONObject("settings")
                ?: JSONObject().also { platformConfig.put("settings", it) }
            settings.put("device_platform", "android")
                .put("device_class", deviceClass)
                .put("device_model", modelLabel)
                .put("locale", locale.getString("locale"))
                .put("accept_languages", locale.getString("locale") + "," + locale.getString("locale").substringBefore("-"))
                .put("timezone_id", locale.getString("timezone_id"))
                .put("geolocation", JSONObject(locale.getJSONObject("geolocation").toString()))
                .put("fonts", JSONArray(root(context).getJSONObject("platforms").getJSONObject("android").getJSONArray("fonts").toString()))
            val viewport = device.getJSONObject("viewport")
            settings.put("screen", JSONObject()
                .put("width", viewport.getInt("width"))
                .put("height", viewport.getInt("height"))
                .put("device_scale_factor", device.getDouble("device_scale_factor"))
                .put("touch", true)
                .put("mobile", deviceClass == "phone"))
            settings.put("hardware", JSONObject()
                .put("hardware_concurrency", device.getInt("hardware_concurrency"))
                .put("device_memory_gb", device.getInt("device_memory")))

            val fp = platformConfig.optJSONObject("fingerprint")
                ?: JSONObject().also { platformConfig.put("fingerprint", it) }
            val existingWebRtcPolicy = fp.optString("webrtc_policy", "").ifBlank {
                profile.optJSONObject("fingerprint")?.optString("webrtc_policy", "default") ?: "default"
            }
            fp.put("device_platform", "android")
                .put("device_class", deviceClass)
                .put("device_model", modelLabel)
                .put("device_preset_id", "android:$deviceClass:" + modelLabel.lowercase().replace(" ", "-"))
                .put("webgl_vendor", device.getString("gpu_vendor"))
                .put("webgl_renderer", device.getString("gpu_renderer"))
                .put("fonts", JSONArray(settings.getJSONArray("fonts").toString()))
                .put("canvas_seed", seed)
                .put("audio_seed", (seed.toLong() * 1103515245L + 12345L).rem(2_000_000_000L).toInt())
                // GeckoView uses its native canvas/audio output until an engine-level implementation is verified.
                .put("canvas_mode", "native")
                .put("audio_mode", "native")
                .put("webrtc_policy", existingWebRtcPolicy)
        }
    }
}
