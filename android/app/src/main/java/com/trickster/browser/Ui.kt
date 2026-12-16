package com.trickster.browser

import android.content.Context
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.util.TypedValue
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView

/** Small helpers so the screens can be built in code. */
object Ui {
    val BG = Color.parseColor("#0E1316")
    val PANEL = Color.parseColor("#161D21")
    val TEXT = Color.parseColor("#E4ECEE")
    val MUTED = Color.parseColor("#7D8D93")
    val ACCENT = Color.parseColor("#57E0C4")
    val BAD = Color.parseColor("#EF6F6C")
    val WARN = Color.parseColor("#F2B84B")

    val SIDEBAR = Color.parseColor("#12181B")
    val RAISED = Color.parseColor("#1C252A")
    val BORDER = Color.parseColor("#263136")
    val CHOSEN = Color.parseColor("#2F544C")

    fun dp(c: Context, v: Int) = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v.toFloat(), c.resources.displayMetrics).toInt()

    fun text(c: Context, s: String, size: Float = 15f, color: Int = TEXT, bold: Boolean = false) = TextView(c).apply {
        text = s; textSize = size; setTextColor(color)
        if (bold) setTypeface(typeface, android.graphics.Typeface.BOLD)
    }

    fun button(c: Context, s: String, primary: Boolean = true, onClick: () -> Unit) = Button(c).apply {
        text = s; isAllCaps = false; textSize = 15f
        setTextColor(if (primary) Color.parseColor("#06201C") else TEXT)
        background = GradientDrawable().apply {
            cornerRadius = dp(c, 10).toFloat()
            setColor(if (primary) ACCENT else PANEL)
        }
        setOnClickListener { onClick() }
    }

    /** The small buttons used in toolbars and table rows. */
    fun small(c: Context, s: String, primary: Boolean = false, onClick: () -> Unit) = button(c, s, primary, onClick).apply {
        textSize = 13f; minHeight = dp(c, 40); minimumHeight = dp(c, 40); minWidth = 0; minimumWidth = 0
        setPadding(dp(c, 12), 0, dp(c, 12), 0)
        background = GradientDrawable().apply { cornerRadius = dp(c, 6).toFloat(); setColor(if (primary) ACCENT else RAISED); if (!primary) setStroke(1, BORDER) }
    }

    fun line(c: Context, upright: Boolean = false) = View(c).apply {
        setBackgroundColor(BORDER); layoutParams = if (upright) LinearLayout.LayoutParams(1, -1) else LinearLayout.LayoutParams(-1, 1) }

    fun input(c: Context, hint: String, password: Boolean = false) = EditText(c).apply {
        this.hint = hint; setHintTextColor(MUTED); setTextColor(TEXT); textSize = 16f
        setSingleLine(true)
        background = GradientDrawable().apply { cornerRadius = dp(c, 10).toFloat(); setColor(PANEL) }
        setPadding(dp(c, 14), dp(c, 12), dp(c, 14), dp(c, 12))
        if (password) inputType = android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD
    }

    fun card(c: Context) = LinearLayout(c).apply {
        orientation = LinearLayout.VERTICAL
        background = GradientDrawable().apply { cornerRadius = dp(c, 12).toFloat(); setColor(PANEL) }
        setPadding(dp(c, 14), dp(c, 12), dp(c, 14), dp(c, 12))
    }

    fun lp(c: Context, top: Int = 0, w: Int = LinearLayout.LayoutParams.MATCH_PARENT) =
        LinearLayout.LayoutParams(w, LinearLayout.LayoutParams.WRAP_CONTENT).apply { topMargin = dp(c, top) }

    fun show(v: View, on: Boolean) { v.visibility = if (on) View.VISIBLE else View.GONE }

    /** Keeps content clear of the status bar, navigation bar and keyboard. */
    fun keepClear(v: View, side: Int = 0) {
        val s = dp(v.context, side)
        androidx.core.view.ViewCompat.setOnApplyWindowInsetsListener(v) { view, all ->
            val i = all.getInsets(androidx.core.view.WindowInsetsCompat.Type.systemBars() or
                androidx.core.view.WindowInsetsCompat.Type.displayCutout() or androidx.core.view.WindowInsetsCompat.Type.ime())
            view.setPadding(i.left + s, i.top, i.right + s, i.bottom)
            androidx.core.view.WindowInsetsCompat.CONSUMED
        }
    }
}
