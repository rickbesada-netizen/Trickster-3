package com.trickster.browser

import okhttp3.Credentials
import okhttp3.OkHttpClient
import okhttp3.Request
import java.net.InetSocketAddress
import java.util.concurrent.TimeUnit

/** Asks an outside service which address it sees, through the same proxy the browser uses. Not for the main thread. */
object ProxyCheck {
    fun run(proxy: Proxy?): String = try {
        val b = OkHttpClient.Builder().callTimeout(20, TimeUnit.SECONDS)
        proxy?.let { p ->
            Proxy.problem(p.type, p.host, p.port, p.username, p.password)?.let { error(it) }
            b.proxy(java.net.Proxy(if (p.type == "socks5") java.net.Proxy.Type.SOCKS else java.net.Proxy.Type.HTTP, InetSocketAddress.createUnresolved(p.host, p.port)))
            b.proxyAuthenticator { _, r ->
                if (p.username.isEmpty() || r.request.header("Proxy-Authorization") != null) null
                else r.request.newBuilder().header("Proxy-Authorization", Credentials.basic(p.username, p.password)).build()
            }
        }
        val began = System.currentTimeMillis()
        b.build().newCall(Request.Builder().url("https://api.ipify.org").build()).execute().use { r ->
            if (!r.isSuccessful) error("The check service answered ${r.code}.")
            (if (proxy != null) "The proxy works." else "No proxy is set, so this is your phone's own address.") +
                "\n\nWebsites see: ${r.body?.string()?.trim().orEmpty()}\nTook ${System.currentTimeMillis() - began} ms"
        }
    } catch (e: Exception) {
        (if (proxy != null) "The proxy didn't work, so websites won't load in this profile." else "No connection.") + "\n\n${e.message ?: ""}"
    }
}
