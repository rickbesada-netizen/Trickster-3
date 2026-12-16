package com.trickster.browser

import android.content.Context
import java.io.File

/** Ask websites for their computer version. On unless you turn it off. A file, so both app processes agree. */
object DesktopSites {
    private fun off(c: Context) = File(c.filesDir, "desktop_sites_off")
    fun on(c: Context) = !off(c).exists()
    fun set(c: Context, on: Boolean) { if (on) off(c).delete() else off(c).writeText("") }
}
