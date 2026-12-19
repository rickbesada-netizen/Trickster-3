package com.trickster.browser

import android.content.Intent
import android.os.Bundle
import android.text.InputType
import android.graphics.drawable.GradientDrawable
import android.view.Gravity
import android.view.View
import android.widget.EditText
import android.widget.HorizontalScrollView
import android.widget.LinearLayout
import android.widget.RadioButton
import android.widget.RadioGroup
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import org.json.JSONObject
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.lifecycle.Lifecycle

class MainActivity : AppCompatActivity() {
    private lateinit var profiles: Profiles
    private lateinit var list: LinearLayout
    private lateinit var status: TextView
    private lateinit var search: EditText
    private var waiting = false
    private var all: List<Profile> = emptyList()
    private lateinit var menu: LinearLayout
    private lateinit var crumb: TextView
    private lateinit var count: TextView
    private var groupFilter: String? = null
    private var limit = PAGE
    private var clientFilter: String? = null
    private var attentionOnly = false
    private var sortBy = 0          // which column, and which way
    private var sortDown = false
    private lateinit var headers: List<TextView>
    private var menuShown = false
    private lateinit var sync: CloudSync
    private var syncing = false
    private var pendingConfigProfile: String? = null
    private val configSave = registerForActivityResult(ActivityResultContracts.CreateDocument("application/json")) { uri ->
        val id = pendingConfigProfile
        pendingConfigProfile = null
        if (uri == null || id == null) return@registerForActivityResult
        Thread {
            val result = try {
                val config = profiles.exportConfig(id)
                (contentResolver.openOutputStream(uri, "wt") ?: error("Couldn't open the export destination.")).use {
                    it.write(config.toString(2).toByteArray(Charsets.UTF_8))
                }
                "Portable profile configuration exported. Browser cookies and saved passwords are not included."
            } catch (e: Exception) { "Export failed: ${e.message}" }
            runOnUiThread { status.text = result; toast(result) }
        }.start()
    }
    private val configOpen = registerForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri == null) return@registerForActivityResult
        Thread {
            val result = try {
                val bytes = (contentResolver.openInputStream(uri) ?: error("Couldn't read that profile configuration.")).use { it.readBytes() }
                require(bytes.size <= 2 * 1024 * 1024) { "Profile configuration file is too large." }
                val source = JSONObject(String(bytes, Charsets.UTF_8))
                val originalId = source.optString("id")
                val restored = profiles.restoreJson(source, preserveId = true)
                val identity = if (restored.id == originalId) "Original profile ID preserved." else "A new profile ID was assigned because the original ID is already used."
                "Imported ${restored.name}. $identity"
            } catch (e: Exception) { "Import failed: ${e.message}" }
            runOnUiThread { status.text = result; toast(result); reload() }
        }.start()
    }

    private var pendingBackupProfile: String? = null
    private var pendingBackupPassword: String? = null
    private val fullBackupSave = registerForActivityResult(ActivityResultContracts.CreateDocument("application/octet-stream")) { uri ->
        val id = pendingBackupProfile
        val password = pendingBackupPassword
        pendingBackupProfile = null; pendingBackupPassword = null
        if (uri == null || id == null || password == null) return@registerForActivityResult
        status.text = "Creating encrypted full-profile backup..."
        Thread {
            val result = try {
                val bytes = FullProfileBackup.create(this, profiles, id, password)
                (contentResolver.openOutputStream(uri, "wt") ?: error("Couldn't open the backup destination.")).use { it.write(bytes) }
                "Encrypted full-profile backup saved."
            } catch (e: Exception) { "Backup failed: ${e.message}" }
            runOnUiThread { status.text = result; toast(result) }
        }.start()
    }
    private val fullBackupOpen = registerForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri == null) return@registerForActivityResult
        val password = EditText(this).apply {
            hint = "Backup password"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
        }
        AlertDialog.Builder(this).setTitle("Restore full profile")
            .setMessage("This creates a new profile, restores its Gecko data and re-encrypts saved logins with this phone's secure storage.")
            .setView(pad(password))
            .setPositiveButton("Restore") { _, _ ->
                val pass = password.text.toString()
                if (pass.length < Backup.MIN_PASSWORD) { toast("Enter the backup password."); return@setPositiveButton }
                whenClosed {
                    status.text = "Restoring encrypted profile..."
                    Thread {
                        val result = try {
                            val bytes = (contentResolver.openInputStream(uri) ?: error("Couldn't read that backup.")).use { it.readBytes() }
                            val restored = FullProfileBackup.restore(this, profiles, bytes, pass)
                            "Restored ${restored.name} as a new profile."
                        } catch (e: Exception) { "Restore failed: ${e.message}" }
                        runOnUiThread { status.text = result; toast(result); reload() }
                    }.start()
                }
            }.setNegativeButton("Cancel", null).show()
    }

    // The browser closes with a result when a website belongs to another profile.
    private val browser: androidx.activity.result.ActivityResultLauncher<Intent> = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { r ->
        val id = r.data?.getStringExtra("profile")
        if (r.resultCode == RESULT_OK && id != null && AppLock.isOpen(this)) open(id, r.data?.getStringExtra("url"))
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        Look.use(this)
        super.onCreate(savedInstanceState)
        profiles = Profiles(this); Cloud.init(this); sync = CloudSync(this, profiles)
        groupFilter = savedInstanceState?.getString("group"); clientFilter = savedInstanceState?.getString("client")
        attentionOnly = savedInstanceState?.getBoolean("attention") ?: false
        getPreferences(MODE_PRIVATE).let { sortBy = it.getInt("sort", 0); sortDown = it.getBoolean("sort_down", false) }
        val wide = resources.configuration.screenWidthDp >= 600
        val view = getPreferences(MODE_PRIVATE)
        val root = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; setBackgroundColor(Ui.BG) }
        Ui.keepClear(root)

        // Side menu, in the same order as Windows
        menu = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(10), dp(12), dp(10), dp(12)) }
        val side = ScrollView(this).apply { setBackgroundColor(Ui.SIDEBAR); addView(menu) }
        val edge = Ui.line(this, upright = true)
        root.addView(side, LinearLayout.LayoutParams(dp(190), -1)); root.addView(edge)
        fun showMenu(on: Boolean) { Ui.show(side, on); Ui.show(edge, on); menuShown = on }
        val key = if (wide) "menu_wide" else "menu_narrow"
        showMenu(view.getBoolean(key, wide))

        val main = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        root.addView(main, LinearLayout.LayoutParams(0, -1, 1f))
        fun bar() = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL; setPadding(dp(12), dp(6), dp(12), dp(6)) }

        val top = bar()
        top.addView(Ui.small(this, "☰") { val on = side.visibility != View.VISIBLE; showMenu(on); view.edit().putBoolean(key, on).apply(); if (Look.layout == Layout.CARDS) render() }
            .apply { contentDescription = "Show or hide the menu" })
        crumb = Ui.text(this, "", 13f, Ui.MUTED).apply { setPadding(dp(12), 0, 0, 0); setSingleLine(true); ellipsize = android.text.TextUtils.TruncateAt.START }
        top.addView(crumb, LinearLayout.LayoutParams(0, -2, 1f))
        main.addView(top); main.addView(Ui.line(this))

        val tools = bar()
        tools.addView(Ui.small(this, "+ New profile", true) { create() })
        tools.addView(Ui.small(this, "Temporary private", false) { createTemporary() })
        search = compact("Search NO., name or client")
        search.addTextChangedListener(object : android.text.TextWatcher {
            override fun afterTextChanged(e: android.text.Editable?) { limit = PAGE; render() }
            override fun beforeTextChanged(a: CharSequence?, b: Int, c: Int, d: Int) {}
            override fun onTextChanged(a: CharSequence?, b: Int, c: Int, d: Int) {}
        })
        tools.addView(search, LinearLayout.LayoutParams(0, dp(40), 1f).apply { leftMargin = dp(8) })
        main.addView(tools)

        val byNo = bar()
        byNo.addView(Ui.text(this, "Open by NO.", 13f, Ui.MUTED))
        val no = compact("e.g. 14").apply { inputType = InputType.TYPE_CLASS_NUMBER; imeOptions = android.view.inputmethod.EditorInfo.IME_ACTION_GO }
        fun openNo() {
            val n = no.text.toString().toIntOrNull() ?: 0
            val p = all.firstOrNull { n > 0 && it.number == n }
            if (p == null) toast("There's no profile with that number.") else openFirst(p)
        }
        no.setOnEditorActionListener { _, _, _ -> openNo(); true }
        byNo.addView(no, LinearLayout.LayoutParams(dp(110), dp(40)).apply { leftMargin = dp(8); rightMargin = dp(8) })
        byNo.addView(Ui.small(this, "Open", true) { openNo() })
        if (Look.layout != Layout.TABLE) byNo.addView(Ui.small(this, "Sort") { sortDialog() }, LinearLayout.LayoutParams(-2, -2).apply { leftMargin = dp(8) })
        main.addView(byNo); main.addView(Ui.line(this))

        // The table. Swipe sideways for the rest of the columns, or turn the phone.
        val table = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        headers = COLUMNS.mapIndexed { i, c -> Ui.text(this, c.first, 12f, Ui.MUTED, true).apply {
            minHeight = dp(32); gravity = Gravity.CENTER_VERTICAL
            if (i < COLUMNS.size - 1) setOnClickListener { sort(i) } } }
        table.addView(row(Ui.SIDEBAR, headers)); table.addView(Ui.line(this))
        list = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        if (Look.layout != Layout.TABLE) {
            list.setPadding(dp(8), dp(8), dp(8), dp(8))
            main.addView(ScrollView(this).apply { addView(list) }, LinearLayout.LayoutParams(-1, 0, 1f))
        } else table.addView(ScrollView(this).apply { addView(list) }, LinearLayout.LayoutParams(-1, 0, 1f))
        if (Look.layout == Layout.TABLE) main.addView(HorizontalScrollView(this).apply { isFillViewport = true; addView(table, android.widget.FrameLayout.LayoutParams(-2, -1)) }, LinearLayout.LayoutParams(-1, 0, 1f))

        main.addView(Ui.line(this))
        val foot = bar()
        status = Ui.text(this, "", 12f, Ui.MUTED); foot.addView(status, LinearLayout.LayoutParams(0, -2, 1f))
        count = Ui.text(this, "", 12f, Ui.MUTED); foot.addView(count)
        main.addView(foot)
        setContentView(root)
        Updates.check(this, false)
        if (savedInstanceState == null && Cloud.signedIn) syncNow()
    }

    override fun onStart() { super.onStart(); AppLock.onStart(this, LockActivity::class.java); reload() }
    override fun onStop() { AppLock.onStop(); super.onStop() }

    private fun reload() {
        all = profiles.list()
        if (groupFilter != null && all.none { it.group == groupFilter }) groupFilter = null
        if (clientFilter != null && all.none { it.client == clientFilter }) clientFilter = null
        drawMenu(); render()
    }

    private fun signOutDialog() {
        AlertDialog.Builder(this).setTitle("Sign out?")
            .setMessage("Profiles already copied to this phone stay here, with their logins. Delete them yourself if you're handing the phone to someone else.")
            .setPositiveButton("Sign out") { _, _ -> Cloud.signOut(); reload() }.setNegativeButton("Cancel", null).show()
    }

    override fun onSaveInstanceState(out: Bundle) { super.onSaveInstanceState(out); out.putString("group", groupFilter)
        out.putString("client", clientFilter); out.putBoolean("attention", attentionOnly) }

    private fun signInDialog() {
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val mail = EditText(this).apply { hint = "Email"; inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS }
        val pass = EditText(this).apply { hint = "Password"; inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD }
        box.addView(mail); box.addView(pass)
        val d = AlertDialog.Builder(this).setTitle("Sign in").setMessage("Use the same email and password as Trickster 2.").setView(pad(box))
            .setPositiveButton("Sign in", null).setNegativeButton("Cancel", null).show()
        val go = d.getButton(AlertDialog.BUTTON_POSITIVE)
        go.setOnClickListener {
            val m = mail.text.toString().trim(); val p = pass.text.toString()
            if (m.isEmpty() || p.isEmpty()) { toast("Enter your email and password."); return@setOnClickListener }
            go.isEnabled = false
            background({ Cloud.signIn(m, p) }) { _, problem ->
                if (problem == null) { d.dismiss(); reload(); syncNow() } else { go.isEnabled = true; toast(problem) }
            }
        }
    }

    private fun syncNow() {
        if (syncing) return
        syncing = true; status.text = "Getting your profiles..."
        background({ sync.run() }) { r, problem ->
            syncing = false
            status.text = problem ?: "${r!!.total} in your account. ${r.added} added, ${r.updated} updated."
            reload()
        }
    }

    private fun <T> background(work: () -> T, done: (T?, String?) -> Unit) {
        kotlin.concurrent.thread {
            var result: T? = null
            val problem = try { result = work(); null } catch (e: Exception) { e.message ?: "That didn't work." }
            runOnUiThread { if (!isFinishing && !isDestroyed) done(result, problem) }
        }
    }

    /** The first time an account profile opens, you choose whether to copy its website logins from Trickster 2. */
    private fun openFirst(p: Profile) {
        if (p.cloudId == null || !Cloud.signedIn || p.json.optBoolean("logins_offered")) { open(p.id, null); return }
        fun go() { attempt { profiles.edit(p.id) { it.put("logins_offered", true) } }; open(p.id, null) }
        AlertDialog.Builder(this).setTitle("Copy this profile's logins?")
            .setMessage("Trickster 2 may have saved website logins for ${p.name}.\n\nWebsites will see a new device: Firefox on this phone. Some may ask to verify it's you, or sign the account out. For an important client account, starting signed out is safer.")
            .setPositiveButton("Copy logins") { _, _ ->
                status.text = "Getting saved logins..."
                background({ Cloud.logins(p.cloudId!!).also { if (it.length() > 0) CloudSync.hand(this, p.id, it) }.length() }) { n, problem ->
                    status.text = ""
                    if (problem != null) toast(problem) else { if (n == 0) toast("No logins were saved for this profile."); go() }
                }
            }
            .setNegativeButton("Start signed out") { _, _ -> go() }.setNeutralButton("Cancel", null).show()
    }

    private fun dp(v: Int) = Ui.dp(this, v)

    private fun compact(hint: String) = Ui.input(this, hint).apply { textSize = 14f; setPadding(dp(10), 0, dp(10), 0) }

    private fun row(color: Int, cells: List<View>) = LinearLayout(this).apply {
        gravity = Gravity.CENTER_VERTICAL; setBackgroundColor(color); setPadding(dp(12), dp(7), dp(12), dp(7))
        cells.forEachIndexed { i, v -> addView(v, LinearLayout.LayoutParams(dp(COLUMNS[i].second), -2).apply { rightMargin = dp(10) }) }
    }

    private fun drawMenu() {
        menu.removeAllViews()
        fun label(s: String) = menu.addView(Ui.text(this, s.uppercase(), 11f, Ui.MUTED, true).apply { setPadding(dp(8), dp(14), 0, dp(4)) })
        fun item(s: String, chosen: Boolean = false, tap: () -> Unit) = menu.addView(Ui.text(this, s, 14f, Ui.TEXT, chosen).apply {
            setPadding(dp(8), 0, dp(8), 0); minHeight = dp(42); gravity = Gravity.CENTER_VERTICAL
            background = GradientDrawable().apply { cornerRadius = dp(6).toFloat(); setColor(if (chosen) Ui.CHOSEN else Ui.SIDEBAR) }
            setOnClickListener { tap() }
        }, LinearLayout.LayoutParams(-1, -2))
        fun choose(g: String?) { groupFilter = g; clientFilter = null; attentionOnly = false; limit = PAGE; drawMenu(); render() }
        val everything = groupFilter == null && clientFilter == null && !attentionOnly
        menu.addView(Ui.text(this, "Trickster 3", 18f, Ui.TEXT, true).apply { setPadding(dp(8), 0, 0, 0) })
        label("Browser profile")
        item("Profile List", everything) { choose(null) }
        val clients = all.map { it.client }.filter { it.isNotBlank() }.distinct().sortedWith(String.CASE_INSENSITIVE_ORDER)
        if (clients.isNotEmpty()) item(clientFilter?.let { "Client: $it" } ?: "Clients  ${clients.size}", clientFilter != null) {
            AlertDialog.Builder(this).setTitle("Show one client").setItems(clients.map { c -> "$c (${all.count { it.client == c }})" }.toTypedArray()) { _, i ->
                choose(null); clientFilter = clients[i]; drawMenu(); render()
            }.setNegativeButton("Close", null).show()
        }
        label("Groups")
        item("All Profiles  ${all.size}", everything) { choose(null) }
        item("Needs attention  ${all.count { it.needsAttention }}", attentionOnly) { choose(null); attentionOnly = true; drawMenu(); render() }
        all.groupingBy { it.group }.eachCount().toSortedMap(String.CASE_INSENSITIVE_ORDER).forEach { (g, n) ->
            if (g.isNotBlank()) item("$g  $n", groupFilter == g) { choose(g) } }
        label("Cloud sync")
        if (Cloud.signedIn) {
            menu.addView(Ui.text(this, Cloud.email ?: "", 12f, Ui.MUTED).apply { setPadding(dp(8), 0, 0, dp(4)) })
            item("Pull profiles") { syncNow() }
            item("Sign out") { signOutDialog() }
        } else item("Sign in") { signInDialog() }
        label("System")
        item("Device & fleet") { AndroidFleet.show(this, profiles) }
        item("Appearance") { appearanceDialog() }
        item("Desktop sites: " + if (DesktopSites.on(this)) "on" else "off") { DesktopSites.set(this, !DesktopSites.on(this)); drawMenu() }
        item("App lock: " + if (AppLock.enabled(this)) "on" else "off") {
            val on = !AppLock.enabled(this)
            if (on && !AppLock.available(this)) toast("Set up a screen lock on this phone first.") else { AppLock.setEnabled(this, on); drawMenu() }
        }
        item("Check for Updates") { Updates.check(this, true) }
        menu.addView(Ui.text(this, "Build ${BuildConfig.VERSION_CODE}", 12f, Ui.MUTED).apply { setPadding(dp(8), dp(6), 0, 0) })
    }

    private fun sort(column: Int) {
        if (column == sortBy) sortDown = !sortDown else { sortBy = column; sortDown = column == 4 }   // newest first for "Last opened"
        getPreferences(MODE_PRIVATE).edit().putInt("sort", sortBy).putBoolean("sort_down", sortDown).apply()
        render()
    }

    private fun sorted(rows: List<Profile>): List<Profile> {
        val text = String.CASE_INSENSITIVE_ORDER
        fun proxyHost(p: Profile) = p.json.optJSONObject("settings")?.optJSONObject("proxy")?.optString("host") ?: ""
        val order: Comparator<Profile> = when (sortBy) {
            1 -> compareBy(text) { it.name }
            2 -> compareBy(text) { it.group }
            3 -> compareBy(text) { proxyHost(it) }
            4 -> compareBy { it.lastOpened }
            else -> compareBy { it.number }
        }
        return rows.sortedWith(if (sortDown) order.reversed() else order).sortedByDescending { it.pinned }   // pinned ones stay on top
    }

    private fun checkProxy(p: Profile) {
        status.text = "Checking the connection for ${p.name}..."
        background({ ProxyCheck.run(profiles.proxy(p)) }) { text, problem ->
            status.text = ""
            AlertDialog.Builder(this).setTitle(p.name).setMessage(text ?: problem).setPositiveButton("Done", null).show()
        }
    }

    private fun notesDialog(p: Profile) {
        val e = EditText(this).apply { setText(p.notes); minLines = 4; gravity = Gravity.TOP
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_MULTI_LINE or InputType.TYPE_TEXT_FLAG_CAP_SENTENCES }
        AlertDialog.Builder(this).setTitle("Notes for ${p.name}").setMessage("Kept on this phone. Notes aren't encrypted, so don't put passwords here.").setView(pad(e))
            .setPositiveButton("Save") { _, _ -> attempt { profiles.edit(p.id) { it.put("notes", e.text.toString().trim().take(5000)) } } }.setNegativeButton("Cancel", null).show()
    }

    private fun render() {
        val q = search.text.toString().trim().lowercase()
        val shown = sorted(all.filter { groupFilter == null || it.group == groupFilter }
            .filter { (clientFilter == null || it.client == clientFilter) && (!attentionOnly || it.needsAttention) }
            .filter { q.isEmpty() || "${it.name} ${it.group} ${it.client} ${it.notes}".lowercase().contains(q) || it.number.toString() == q })
        headers.forEachIndexed { i, h -> h.text = COLUMNS[i].first + if (i != sortBy) "" else if (sortDown) " ▼" else " ▲" }
        crumb.text = "Dashboard / Browser Profile / ${groupFilter ?: clientFilter ?: if (attentionOnly) "Needs attention" else "Profile List"}"
        count.text = if (shown.size == all.size) "${all.size} profiles" else "${shown.size} of ${all.size} profiles"
        list.removeAllViews()
        when (Look.layout) {
            Layout.CARDS -> drawCards(shown.take(limit))
            Layout.COMPACT -> shown.take(limit).forEach { drawCompact(it) }
            Layout.TABLE -> Unit
        }
        if (Look.layout == Layout.TABLE) for (p in shown.take(limit)) {
            val name = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
            name.addView(Ui.text(this, (if (p.pinned) "★ " else "") + p.name, 14f, Ui.TEXT, true))
            if (p.notes.isNotBlank()) name.addView(Ui.text(this, p.notes.lineSequence().first().take(60), 12f, Ui.WARN))
            val androidConfig = p.json.optJSONObject("platform_fingerprints")?.optJSONObject("android")
            val androidSettings = androidConfig?.optJSONObject("settings")
            val deviceLabel = androidSettings?.optString("device_model", "") ?: ""
            if (deviceLabel.isNotBlank()) {
                val localeLabel = androidSettings?.optString("locale", "") ?: ""
                name.addView(Ui.text(this, "Android fingerprint: $deviceLabel", 11f, Ui.MUTED))
                if (localeLabel.isNotBlank()) name.addView(Ui.text(this, "Locale: $localeLabel", 11f, Ui.MUTED))
            } else {
                name.addView(Ui.text(this, "Android fingerprint: not configured", 11f, Ui.MUTED))
            }
            if (p.client.isNotBlank()) name.addView(Ui.text(this, p.client, 12f, Ui.MUTED))
            val proxy = p.json.optJSONObject("settings")?.optJSONObject("proxy")
            val ops = LinearLayout(this)
            ops.addView(Ui.small(this, "Open", true) { openFirst(p) })
            ops.addView(Ui.small(this, "Fingerprint") { fingerprintDialog(p) }, LinearLayout.LayoutParams(-2, -2).apply { leftMargin = dp(6) })
            ops.addView(Ui.small(this, "Proxy") { proxyDialog(p) }, LinearLayout.LayoutParams(-2, -2).apply { leftMargin = dp(6) })
            ops.addView(Ui.small(this, "More") { actions(p) }, LinearLayout.LayoutParams(-2, -2).apply { leftMargin = dp(6) })
            list.addView(row(Ui.BG, listOf(
                Ui.text(this, if (p.number > 0) p.number.toString() else "–", 13f, Ui.ACCENT), name,
                Ui.text(this, p.group.ifBlank { "–" }, 13f),
                Ui.text(this, proxy?.let { "${it.optString("host")}:${it.optInt("port")}" } ?: "No proxy", 13f, if (proxy == null) Ui.MUTED else Ui.TEXT),
                Ui.text(this, if (p.lastOpened > 0) android.text.format.DateUtils.getRelativeTimeSpanString(p.lastOpened).toString() else "Never", 13f, Ui.MUTED), ops)).apply { setOnClickListener { actions(p) } })   // tap anywhere on the row for the same actions
            list.addView(Ui.line(this))
        }
        if (shown.size > limit) list.addView(Ui.small(this, "Show more (${shown.size - limit} left)") { limit += PAGE; render() }, LinearLayout.LayoutParams(-2, -2).apply { setMargins(dp(12), dp(10), 0, dp(10)) })
        val empty = when { all.isEmpty() -> "No profiles yet.\nPress + New profile, or open the menu and sign in."; shown.isEmpty() -> "No profiles match."; else -> null }
        if (empty != null) list.addView(Ui.text(this, empty, 15f, Ui.MUTED).apply { setPadding(dp(16), dp(20), 0, 0) })
    }

    private fun proxyText(p: Profile) = p.json.optJSONObject("settings")?.optJSONObject("proxy")?.let { "${it.optString("host")}:${it.optInt("port")}" } ?: "No proxy"

    private fun lastText(p: Profile) = if (p.lastOpened > 0) "Opened " + android.text.format.DateUtils.getRelativeTimeSpanString(p.lastOpened) else "Never opened"

    /** As many cards side by side as fit: one on an upright phone, more when it is turned or on a tablet. */
    private fun drawCards(shown: List<Profile>) {
        val room = resources.configuration.screenWidthDp - (if (menuShown) 191 else 0) - 16
        val across = maxOf(1, room / 270)
        shown.chunked(across).forEach { some ->
            val line = LinearLayout(this)
            some.forEach { line.addView(card(it), LinearLayout.LayoutParams(0, -1, 1f).apply { setMargins(dp(5), dp(5), dp(5), dp(5)) }) }
            repeat(across - some.size) { line.addView(View(this), LinearLayout.LayoutParams(0, 1, 1f).apply { setMargins(dp(5), 0, dp(5), 0) }) }
            list.addView(line, LinearLayout.LayoutParams(-1, -2))
        }
    }

    private fun card(p: Profile): View = Ui.card(this).apply {
        val top = LinearLayout(this@MainActivity).apply { gravity = Gravity.CENTER_VERTICAL }
        if (p.number > 0) top.addView(Ui.text(context, p.number.toString(), 12f, Ui.TEXT, true).apply {
            setPadding(dp(8), dp(2), dp(8), dp(2)); background = GradientDrawable().apply { cornerRadius = dp(8).toFloat(); setColor(Ui.CHOSEN) } },
            LinearLayout.LayoutParams(-2, -2).apply { rightMargin = dp(8) })
        top.addView(Ui.text(context, (if (p.pinned) "★ " else "") + p.name, 16f, Ui.TEXT, true).apply { maxLines = 2; ellipsize = android.text.TextUtils.TruncateAt.END }, LinearLayout.LayoutParams(0, -2, 1f))
        addView(top)
        addView(Ui.text(context, listOf(p.client, p.group).filter { it.isNotBlank() }.joinToString("  ·  "), 13f, Ui.ACCENT), Ui.lp(context, 4))
        if (p.notes.isNotBlank()) addView(Ui.text(context, p.notes.lineSequence().first().take(80), 13f, Ui.WARN), Ui.lp(context, 4))
        addView(Ui.text(context, proxyText(p) + "\n" + lastText(p), 13f, Ui.MUTED), Ui.lp(context, 6))
        addView(View(context), LinearLayout.LayoutParams(1, 0, 1f))   // keeps the buttons level across a row
        val ops = LinearLayout(context)
        ops.addView(Ui.small(context, "Open", true) { openFirst(p) }, LinearLayout.LayoutParams(0, -2, 1f))
        ops.addView(Ui.small(context, "Proxy") { proxyDialog(p) }, LinearLayout.LayoutParams(-2, -2).apply { leftMargin = dp(6) })
        ops.addView(Ui.small(context, "More") { actions(p) }, LinearLayout.LayoutParams(-2, -2).apply { leftMargin = dp(6) })
        addView(ops, Ui.lp(context, 10))
        setOnClickListener { actions(p) }
    }

    private fun drawCompact(p: Profile) {
        val line = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL; setPadding(dp(6), dp(3), dp(2), dp(3)); minimumHeight = dp(48) }
        line.addView(Ui.text(this, if (p.number > 0) p.number.toString() else "–", 12f, Ui.ACCENT), LinearLayout.LayoutParams(dp(38), -2))
        line.addView(Ui.text(this, (if (p.pinned) "★ " else "") + p.name, 14f).apply { setSingleLine(true); ellipsize = android.text.TextUtils.TruncateAt.MIDDLE }, LinearLayout.LayoutParams(0, -2, 1f).apply { rightMargin = dp(8) })
        line.addView(Ui.small(this, "Open", true) { openFirst(p) })
        line.setOnClickListener { actions(p) }
        list.addView(line); list.addView(Ui.line(this))
    }

    private fun sortDialog() {
        val names = COLUMNS.dropLast(1).mapIndexed { i, c -> c.first + if (i != sortBy) "" else if (sortDown) "  ▼" else "  ▲" }
        AlertDialog.Builder(this).setTitle("Sort by (tap again to reverse)").setItems(names.toTypedArray()) { _, i -> sort(i) }.setNegativeButton("Close", null).show()
    }

    private fun appearanceDialog() {
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val dialog = AlertDialog.Builder(this).setTitle("Appearance").setView(ScrollView(this).apply { addView(pad(box)) }).setNegativeButton("Close", null).create()
        fun pick(theme: Theme, layout: Layout) {
            dialog.dismiss()
            if (theme !== Look.theme || layout != Look.layout) { Look.save(this, theme, layout); recreate() }
        }
        fun choice(label: String, on: Boolean, colours: List<Int>, tap: () -> Unit) {
            val line = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL; minimumHeight = dp(48); setOnClickListener { tap() }
                contentDescription = label + if (on) ", selected" else "" }
            colours.forEach { c -> line.addView(View(this).apply { background = GradientDrawable().apply { setColor(c); setStroke(1, Ui.BORDER) } }, LinearLayout.LayoutParams(dp(22), dp(28))) }
            line.addView(Ui.text(this, label, 16f, Ui.TEXT, on), LinearLayout.LayoutParams(0, -2, 1f).apply { leftMargin = if (colours.isEmpty()) 0 else dp(12) })
            if (on) line.addView(Ui.text(this, "✓", 18f, Ui.ACCENT, true))
            box.addView(line)
        }
        box.addView(Ui.text(this, "Colours", 13f, Ui.MUTED, true))
        Look.themes.forEach { t -> choice(t.label, t === Look.theme, listOf(t.bg, t.raised, t.accent, t.text)) { pick(t, Look.layout) } }
        box.addView(Ui.text(this, "Layout", 13f, Ui.MUTED, true), Ui.lp(this, 14))
        Layout.entries.forEach { l -> choice(l.label, l == Look.layout, emptyList()) { pick(Look.theme, l) } }
        dialog.show()
    }

    private fun actions(p: Profile) {
        val privateLabel = "Private browsing profile: " +
            if (p.json.optJSONObject("settings")?.optBoolean("private_browsing", false) == true) "on" else "off"
        AlertDialog.Builder(this).setTitle(p.name).setItems(arrayOf(
            "Open", "Rename", "Group", "Start page", "Proxy", "Fingerprint", "Duplicate",
            "Delete", "Encrypted full backup", "Restore encrypted backup", "Export portable config", "Import portable config", privateLabel, "WebRTC privacy policy", "Gecko fingerprint resistance",
            if (p.pinned) "Unpin from top" else "Pin to top", "Notes", "Check connection"
        )) { _, i ->
            when (i) {
                0 -> openFirst(p)
                1 -> ask("Rename profile", "Name", p.name) { profiles.rename(p.id, it) }
                2 -> ask("Group", "Group name", p.group) { value ->
                    profiles.edit(p.id) { it.put("group", value.ifEmpty { "General" }) }
                }
                3 -> ask("Start page", "https://", p.startUrl) { value ->
                    profiles.edit(p.id) {
                        it.put("start_url", if (value.isEmpty() || value.startsWith("http://") || value.startsWith("https://")) value else "https://$value")
                    }
                }
                4 -> proxyDialog(p)
                5 -> fingerprintDialog(p)
                6 -> attempt { profiles.duplicate(p.id); toast("Copied the settings. The copy is signed out.") }
                7 -> AlertDialog.Builder(this).setTitle("Delete ${p.name}?")
                    .setMessage("This permanently deletes its logins, saved passwords, bookmarks and website data from this phone." +
                        if (p.cloudId != null) " It stays in your Trickster account and in Trickster 2." else "")
                    .setPositiveButton("Delete") { _, _ ->
                        whenClosed { attempt { profiles.delete(p.id); CloudSync.take(this, p.id); if (p.cloudId != null) sync.forget(p.id) } }
                    }.setNegativeButton("Cancel", null).show()
                8 -> createFullBackup(p)
                9 -> fullBackupOpen.launch(arrayOf("application/octet-stream", "*/*"))
                10 -> {
                    pendingConfigProfile = p.id
                    configSave.launch("Trickster-Profile-${p.name.replace(Regex("[^A-Za-z0-9_-]"), "_")}.json")
                }
                11 -> configOpen.launch(arrayOf("application/json", "*/*"))
                12 -> attempt {
                    profiles.edit(p.id) { o ->
                        val settings = o.optJSONObject("settings") ?: org.json.JSONObject().also { o.put("settings", it) }
                        settings.put("private_browsing", !settings.optBoolean("private_browsing", false))
                    }
                    toast("Private browsing setting saved. Reopen this profile to apply it.")
                }
                13 -> webrtcDialog(p)
                14 -> resistanceDialog(p)
                15 -> attempt { profiles.edit(p.id) { it.put("pinned", !p.pinned) } }
                16 -> notesDialog(p)
                17 -> checkProxy(p)
            }
        }.setNegativeButton("Close", null).show()
    }

    private fun createFullBackup(p: Profile) {
        val password = EditText(this).apply {
            hint = "At least ${Backup.MIN_PASSWORD} characters"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
        }
        AlertDialog.Builder(this).setTitle("Encrypt complete profile backup")
            .setMessage("Includes Firefox/Gecko profile data, bookmarks, history, tab sets, saved website logins and proxy credentials. The browser must be closed before copying its data.")
            .setView(pad(password))
            .setPositiveButton("Continue") { _, _ ->
                val value = password.text.toString()
                if (value.length < Backup.MIN_PASSWORD) { toast("Use at least ${Backup.MIN_PASSWORD} characters."); return@setPositiveButton }
                pendingBackupProfile = p.id
                pendingBackupPassword = value
                whenClosed { fullBackupSave.launch("Trickster-3-${p.name.replace(Regex("[^A-Za-z0-9_-]"), "_")}.t3backup") }
            }.setNegativeButton("Cancel", null).show()
    }

    private fun resistanceDialog(p: Profile) {
        val current = p.json.optJSONObject("platform_fingerprints")?.optJSONObject("android")
            ?.optJSONObject("fingerprint")?.optBoolean("resist_fingerprinting", false) ?: false
        AlertDialog.Builder(this).setTitle("Gecko fingerprint resistance")
            .setMessage("This uses Firefox's built-in resistance to reduce fingerprinting entropy. It standardizes some values and does not imitate the selected phone model. It may affect site compatibility.")
            .setPositiveButton(if (current) "Disable" else "Enable") { _, _ ->
                attempt {
                    profiles.edit(p.id) { o ->
                        val platforms = o.optJSONObject("platform_fingerprints") ?: org.json.JSONObject().also { o.put("platform_fingerprints", it) }
                        val android = platforms.optJSONObject("android") ?: org.json.JSONObject().also { platforms.put("android", it) }
                        val fp = android.optJSONObject("fingerprint") ?: org.json.JSONObject().also { android.put("fingerprint", it) }
                        fp.put("resist_fingerprinting", !current)
                    }
                    toast("Gecko fingerprint resistance setting saved. Reopen the profile to apply it.")
                }
            }.setNegativeButton("Cancel", null).show()
    }

    private fun webrtcDialog(p: Profile) {
        val policies = arrayOf("Default", "Block non-proxied UDP", "Disable WebRTC")
        val values = arrayOf("default", "disable_non_proxied_udp", "disable")
        val current = p.json.optJSONObject("platform_fingerprints")?.optJSONObject("android")
            ?.optJSONObject("fingerprint")?.optString("webrtc_policy")
            ?: p.json.optJSONObject("fingerprint")?.optString("webrtc_policy", "default") ?: "default"
        val selected = values.indexOf(current).coerceAtLeast(0)
        AlertDialog.Builder(this).setTitle("WebRTC privacy · " + p.name)
            .setSingleChoiceItems(policies, selected) { dialog, which ->
                attempt {
                    profiles.edit(p.id) { o ->
                        val platforms = o.optJSONObject("platform_fingerprints") ?: org.json.JSONObject().also { o.put("platform_fingerprints", it) }
                        val android = platforms.optJSONObject("android") ?: org.json.JSONObject().also { platforms.put("android", it) }
                        val fp = android.optJSONObject("fingerprint") ?: org.json.JSONObject().also { android.put("fingerprint", it) }
                        fp.put("webrtc_policy", values[which])
                    }
                    toast("WebRTC policy saved. Reopen the browser profile to apply it.")
                }
                dialog.dismiss()
            }.setNegativeButton("Cancel", null).show()
    }

    private fun fingerprintDialog(p: Profile) {
        val devices = FingerprintCatalogue.androidDevices(this)
        val labels = devices.map { (kind, device) -> "${device.optString("label")}  •  ${kind}" }.toTypedArray()
        AlertDialog.Builder(this).setTitle("Choose an Android device fingerprint")
            .setItems(labels) { _, index ->
                val (kind, device) = devices[index]
                val locales = FingerprintCatalogue.locales(this)
                val localeLabels = locales.map { it.optString("label") }.toTypedArray()
                AlertDialog.Builder(this).setTitle("Choose locale, timezone and location")
                    .setItems(localeLabels) { _, localeIndex ->
                        attempt {
                            FingerprintCatalogue.apply(this, profiles, p.id, kind, device.optString("label"), localeLabels[localeIndex])
                            toast("Saved ${device.optString("label")} fingerprint to ${p.name}. GeckoView's engine-level support is shown separately.")
                        }
                    }.show()
            }.setNegativeButton("Cancel", null).show()
    }

    /** New Android profiles should enter the device/locale setup immediately after naming. */
    private fun create() = ask("New profile", "Name", "") { name ->
        require(name.isNotBlank()) { "Enter a name for the profile first." }
        val profile = profiles.create(name)
        reload()
        toast("Profile created. Choose its Android device fingerprint next.")
        fingerprintDialog(profile)
    }

    private fun createTemporary() {
        attempt {
            val p = profiles.create("Temporary private profile")
            profiles.edit(p.id) { o ->
                val settings = o.optJSONObject("settings") ?: org.json.JSONObject().also { o.put("settings", it) }
                settings.put("temporary", true).put("private_browsing", true)
            }
            open(p.id, null)
        }
    }

    override fun onResume() {
        super.onResume()
        if (::profiles.isInitialized && ::status.isInitialized && profiles.list().any {
            it.json.optJSONObject("settings")?.optBoolean("temporary", false) == true
        }) {
            whenClosed { profiles.cleanupTemporary(); reload() }
        }
    }

    private fun ask(title: String, hint: String, value: String, then: (String) -> Unit) {
        val e = EditText(this).apply { this.hint = hint; setText(value); setSingleLine(true); setSelection(text.length) }
        AlertDialog.Builder(this).setTitle(title).setView(pad(e)).setPositiveButton("Save") { _, _ -> attempt { then(e.text.toString().trim()) } }
            .setNegativeButton("Cancel", null).show()
    }

    private fun pad(v: View) = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL; setPadding(Ui.dp(context, 22), Ui.dp(context, 8), Ui.dp(context, 22), 0); addView(v, LinearLayout.LayoutParams(-1, -2)) }

    private fun attempt(work: () -> Unit) { try { work() } catch (e: Exception) { toast(e.message ?: "That didn't work.") }; reload() }

    private fun proxyDialog(p: Profile) {
        val now = profiles.proxy(p)
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val http = RadioButton(this).apply { id = View.generateViewId(); text = "HTTP" }
        val socks = RadioButton(this).apply { id = View.generateViewId(); text = "SOCKS5" }
        val kind = RadioGroup(this).apply { orientation = RadioGroup.HORIZONTAL; addView(http); addView(socks); check(if (now?.type == "socks5") socks.id else http.id) }
        fun field(h: String, v: String, t: Int = InputType.TYPE_CLASS_TEXT) = EditText(this).apply { hint = h; inputType = t; setText(v); box.addView(this) }
        box.addView(kind)
        val host = field("Host", now?.host ?: "", InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI)
        val port = field("Port", now?.port?.toString() ?: "", InputType.TYPE_CLASS_NUMBER)
        val user = field("Username (optional)", now?.username ?: "")
        val pass = field("Password (optional)", now?.password ?: "", InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD)
        val d = AlertDialog.Builder(this).setTitle("Proxy for ${p.name}").setView(ScrollView(this).apply { addView(pad(box)) })
            .setPositiveButton("Save", null).setNegativeButton("Cancel", null)
            .setNeutralButton("No proxy") { _, _ -> attempt { profiles.setProxy(p.id, null) } }.show()
        d.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
            val type = if (kind.checkedRadioButtonId == socks.id) "socks5" else "http"
            val h = host.text.toString().trim(); val n = port.text.toString().toIntOrNull() ?: 0
            val u = user.text.toString().trim(); val w = pass.text.toString()
            val problem = Proxy.problem(type, h, n, u, w)
            if (problem != null) toast(problem) else { attempt { profiles.setProxy(p.id, Proxy(type, h, n, u, w)) }; d.dismiss() }
        }
    }

    /** The last profile needs a few seconds to save its logins and stop. Two must never share an engine. */
    private fun whenClosed(triesLeft: Int = 40, then: () -> Unit) {
        if (triesLeft == 40) { if (waiting) return; waiting = true }
        val am = getSystemService(ACTIVITY_SERVICE) as android.app.ActivityManager
        val busy = am.runningAppProcesses?.any { it.processName == "$packageName:browser" || it.processName == "$packageName:chromium" } == true
        if (busy && triesLeft > 0) {
            status.text = "Saving and closing the last profile..."
            status.postDelayed({ whenClosed(triesLeft - 1, then) }, 250); return
        }
        waiting = false; status.text = ""
        if (busy) { toast("The last profile is still closing. Try again in a moment."); return }
        // If you left the app while waiting, do nothing behind your back.
        if (lifecycle.currentState.isAtLeast(Lifecycle.State.STARTED) && AppLock.isOpen(this)) then()
    }

    private fun open(id: String, url: String?) = whenClosed {
        attempt { profiles.edit(id) { it.put("last_opened", System.currentTimeMillis()) } }
        AppLock.stayingInside()
        browser.launch(Intent(this, BrowserActivity::class.java)
            .putExtra("profile", id).putExtra("url", url).putExtra(AppLock.EXTRA_UNLOCKED, true))
    }

    private fun toast(s: String) = Toast.makeText(this, s, Toast.LENGTH_LONG).show()

    private companion object {
        const val PAGE = 100
        /** Title and width of each column. */
        val COLUMNS = listOf("NO." to 40, "Profile" to 220, "Group" to 100, "Proxy" to 180, "Last opened" to 110, "Operation" to 210)
    }
}
