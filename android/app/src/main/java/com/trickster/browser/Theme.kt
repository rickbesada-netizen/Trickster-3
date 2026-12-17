package com.trickster.browser

import android.app.Activity
import android.content.Context
import androidx.appcompat.app.AppCompatDelegate
import androidx.core.view.WindowCompat
import java.io.File

/** A colour theme. Every text colour here has a contrast of at least 5.5 to 1, so all of them are easy to read. */
class Theme(
    val key: String, val label: String, val light: Boolean, val bg: Int, val panel: Int, val raised: Int, val sidebar: Int, val border: Int,
    val text: Int, val muted: Int, val accent: Int, val onAccent: Int, val chosen: Int, val warn: Int, val bad: Int, val style: Int
)

enum class Layout(val label: String) { TABLE("Table"), CARDS("Cards"), COMPACT("Compact list") }

/** The chosen look. Any theme works with any layout. Kept in a file so both app processes see the same choice. */
object Look {
    val themes = listOf(
        Theme("trickster", "Trickster", false, 0xFF0E1316.toInt(), 0xFF161D21.toInt(), 0xFF1C252A.toInt(), 0xFF12181B.toInt(), 0xFF2B383E.toInt(), 0xFFE4ECEE.toInt(), 0xFF93A3A9.toInt(), 0xFF57E0C4.toInt(), 0xFF06201C.toInt(), 0xFF2F544C.toInt(), 0xFFF2B84B.toInt(), 0xFFF58482.toInt(), R.style.Theme_Trickster_Trickster),
        Theme("midnight", "Midnight", false, 0xFF0B1020.toInt(), 0xFF131A30.toInt(), 0xFF1B2442.toInt(), 0xFF0F1528.toInt(), 0xFF2A3558.toInt(), 0xFFE8ECFA.toInt(), 0xFF9AA6CC.toInt(), 0xFF7AA2FF.toInt(), 0xFF071230.toInt(), 0xFF29407E.toInt(), 0xFFF5C26B.toInt(), 0xFFFF8A94.toInt(), R.style.Theme_Trickster_Midnight),
        Theme("plum", "Plum", false, 0xFF17101D.toInt(), 0xFF21182A.toInt(), 0xFF2C2138.toInt(), 0xFF1B1322.toInt(), 0xFF41314F.toInt(), 0xFFF3EAF7.toInt(), 0xFFB5A1C2.toInt(), 0xFFE79BE8.toInt(), 0xFF2A0A2E.toInt(), 0xFF5A3363.toInt(), 0xFFF4C06A.toInt(), 0xFFFF8D9B.toInt(), R.style.Theme_Trickster_Plum),
        Theme("ember", "Ember", false, 0xFF17120E.toInt(), 0xFF211A14.toInt(), 0xFF2C231B.toInt(), 0xFF1B1510.toInt(), 0xFF44372A.toInt(), 0xFFF6EDE3.toInt(), 0xFFB9A78F.toInt(), 0xFFFFB057.toInt(), 0xFF2B1600.toInt(), 0xFF63431C.toInt(), 0xFFFFD36B.toInt(), 0xFFFF8F7E.toInt(), R.style.Theme_Trickster_Ember),
        Theme("daylight", "Daylight", true, 0xFFF5F7F8.toInt(), 0xFFFFFFFF.toInt(), 0xFFEAF0F1.toInt(), 0xFFECF1F2.toInt(), 0xFFC9D4D7.toInt(), 0xFF142024.toInt(), 0xFF50626A.toInt(), 0xFF00695C.toInt(), 0xFFFFFFFF.toInt(), 0xFFC6E6E0.toInt(), 0xFF7A4E00.toInt(), 0xFFB3261E.toInt(), R.style.Theme_Trickster_Daylight),
        Theme("contrast", "High contrast", false, 0xFF000000.toInt(), 0xFF0A0A0A.toInt(), 0xFF1A1A1A.toInt(), 0xFF000000.toInt(), 0xFF8C8C8C.toInt(), 0xFFFFFFFF.toInt(), 0xFFD6D6D6.toInt(), 0xFFFFE600.toInt(), 0xFF000000.toInt(), 0xFF4D4500.toInt(), 0xFFFFB84D.toInt(), 0xFFFF9C9C.toInt(), R.style.Theme_Trickster_Contrast),
    )
    var theme = themes[0]
        private set
    var layout = Layout.TABLE
        private set

    private fun file(c: Context) = File(c.filesDir, "appearance")

    /** Call first thing in onCreate, before the screen is made. */
    fun use(a: Activity) {
        val saved = try { file(a).readText().split(",") } catch (e: java.io.IOException) { emptyList() }
        theme = themes.find { it.key == saved.getOrNull(0) } ?: themes[0]
        layout = Layout.entries.find { it.name == saved.getOrNull(1) } ?: Layout.TABLE
        AppCompatDelegate.setDefaultNightMode(if (theme.light) AppCompatDelegate.MODE_NIGHT_NO else AppCompatDelegate.MODE_NIGHT_YES)
        a.setTheme(theme.style)
        val bars = WindowCompat.getInsetsController(a.window, a.window.decorView)
        bars.isAppearanceLightStatusBars = theme.light; bars.isAppearanceLightNavigationBars = theme.light
    }

    fun save(c: Context, theme: Theme, layout: Layout) = file(c).writeText(theme.key + "," + layout.name)
}
