package com.trickster.browser

import android.content.Context
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.net.URLEncoder
import java.util.concurrent.TimeUnit

class CloudError(message: String, val code: Int = 0) : Exception(message)

/**
 * Signs in to the same account as Trickster 2. READ ONLY: apart from signing in, it only ever asks
 * for data, so nothing in Trickster 2 can be changed or deleted from here.
 * Only use it from the main app process. Sign-in tokens change often, and two processes would clash.
 */
object Cloud {
    private val http = OkHttpClient.Builder().connectTimeout(20, TimeUnit.SECONDS).readTimeout(40, TimeUnit.SECONDS).build()
    private val json = "application/json".toMediaType()
    private const val BASE = BuildConfig.SUPABASE_URL
    private const val PAGE = 500

    private lateinit var ctx: Context
    private val prefs get() = ctx.getSharedPreferences("trickster_account", Context.MODE_PRIVATE)
    fun init(c: Context) { ctx = c.applicationContext }

    val email: String? get() = prefs.getString("email", null)
    val orgId: String? get() = prefs.getString("org", null)
    private val access get() = prefs.getString("access", null)
    private val refresh get() = prefs.getString("refresh", null)
    val signedIn get() = refresh != null && orgId != null

    @Synchronized private fun call(path: String, post: JSONObject? = null, auth: Boolean = true, retry: Boolean = true): String {
        val req = Request.Builder().url(BASE + path).header("apikey", BuildConfig.SUPABASE_KEY)
        if (auth) req.header("Authorization", "Bearer " + (access ?: throw CloudError("Sign in again.", 401)))
        if (post != null) req.post(post.toString().toRequestBody(json))
        try {
            http.newCall(req.build()).execute().use { r ->
                val body = r.body?.string() ?: ""
                if (r.isSuccessful) return body
                if (!(r.code == 401 && auth && retry && refresh != null)) {
                    val msg = try { JSONObject(body).let { it.optString("msg", it.optString("message", it.optString("error_description"))) } } catch (e: Exception) { "" }
                    throw CloudError(msg.ifBlank { "The server answered with error ${r.code}." }, r.code)
                }
            }
        } catch (e: java.io.IOException) { throw CloudError("No internet connection.", -1) }
        save(JSONObject(call("/auth/v1/token?grant_type=refresh_token", JSONObject().put("refresh_token", refresh), auth = false)))
        return call(path, post, auth, retry = false)
    }

    private fun save(o: JSONObject) {
        prefs.edit().putString("access", o.getString("access_token")).putString("refresh", o.getString("refresh_token")).commit()
    }

    fun signIn(mail: String, password: String) {
        try {
            save(JSONObject(call("/auth/v1/token?grant_type=password", JSONObject().put("email", mail).put("password", password), auth = false)))
            val user = JSONObject(call("/auth/v1/user")).getString("id")
            val m = JSONArray(call("/rest/v1/memberships?select=org_id&user_id=eq.$user&limit=1"))
            if (m.length() == 0) throw CloudError("This account has no Trickster organisation yet. Sign in on Trickster 2 for Windows once first.")
            prefs.edit().putString("email", mail).putString("org", m.getJSONObject(0).getString("org_id")).commit()
        } catch (e: Exception) { signOut(); throw e }
    }

    fun signOut() { prefs.edit().clear().commit() }

    /** Every profile in the account. */
    fun profiles(): List<JSONObject> {
        val all = ArrayList<JSONObject>()
        while (true) {
            val page = JSONArray(call("/rest/v1/browser_profiles?select=profile_id,config,proxy&org_id=eq.$orgId&order=profile_id.asc&limit=$PAGE&offset=${all.size}"))
            for (i in 0 until page.length()) all.add(page.getJSONObject(i))
            if (page.length() < PAGE) return all
        }
    }

    /** The website logins that Trickster 2 saved for this profile, or an empty list. */
    fun logins(profileId: String): JSONArray {
        val name = URLEncoder.encode(profileId, "UTF-8").replace("+", "%20")
        return try {
            JSONObject(call("/storage/v1/object/authenticated/profile-sessions/$orgId/$name.state.json")).optJSONArray("cookies") ?: JSONArray()
        } catch (e: CloudError) { if (e.code == 400 || e.code == 404) JSONArray() else throw e }
    }
}
