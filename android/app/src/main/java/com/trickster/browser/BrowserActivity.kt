package com.trickster.browser

import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.KeyEvent
import android.view.View
import android.view.inputmethod.EditorInfo
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ProgressBar
import androidx.appcompat.app.AppCompatActivity
import org.mozilla.geckoview.GeckoResult
import org.mozilla.geckoview.GeckoRuntime
import org.mozilla.geckoview.GeckoRuntimeSettings
import org.mozilla.geckoview.GeckoSession
import org.mozilla.geckoview.GeckoSessionSettings
import org.mozilla.geckoview.GeckoView
import org.mozilla.geckoview.Autocomplete
import androidx.appcompat.app.AlertDialog
import org.mozilla.geckoview.AllowOrDeny
import org.mozilla.geckoview.ContentBlocking
import org.mozilla.geckoview.StorageController
import org.mozilla.geckoview.WebExtension
import org.mozilla.geckoview.WebResponse
import org.json.JSONArray
import org.json.JSONObject
import kotlin.concurrent.thread
import java.io.File

/**
 * One profile in a REAL browser engine (Firefox's GeckoView), not Android's embedded WebView, so
 * sites such as Google accept sign-in. Each profile has its own storage folder, so logins stay
 * separate and are still there next time. Each profile runs in its own process; closing it
 * stops that process, so the next profile starts clean with its own proxy.
 */
class BrowserActivity : AppCompatActivity() {
    private companion object { const val MAX_TABS = 20 }

    private lateinit var view: GeckoView
    private val tabs = ArrayList<Tab>()
    private lateinit var tab: Tab
    private val session: GeckoSession get() = tab.session
    private var canBack: Boolean get() = tab.canBack; set(v) { tab.canBack = v }
    private var pagePort: WebExtension.Port? get() = tab.pagePort; set(v) { tab.pagePort = v }
    private var pageOrigin: String get() = tab.pageOrigin; set(v) { tab.pageOrigin = v }
    private var loginHelper: WebExtension? = null
    private lateinit var tabsBtn: android.widget.Button
    private lateinit var findBar: LinearLayout
    private lateinit var findText: EditText
    private lateinit var progressBar: ProgressBar
    private lateinit var downloads: Downloads
    private val sitePermissions = SitePermissions(this)
    private val prompts = WebPrompts(this) { proxyUser to proxyPass }
    private var fullScreen = false
    private lateinit var chrome: List<View>
    private var hidden: List<View> = emptyList()
    private lateinit var profile: Profile
    private var proxy: Proxy? = null
    private var blocked = 0
    private lateinit var routes: SiteRoutes
    private val stayHere = HashSet<String>()
    private var backupPassword = ""
    private val saveFile = registerForActivityResult(
        androidx.activity.result.contract.ActivityResultContracts.CreateDocument("application/octet-stream")) { it?.let(::writeBackup) }
    private val openFile = registerForActivityResult(
        androidx.activity.result.contract.ActivityResultContracts.OpenDocument()) { it?.let(::readBackup) }
    private lateinit var address: EditText
    private var runtime: GeckoRuntime? = null
    private lateinit var statusLine: android.widget.TextView
    private var loaded = false
    private var filterReady = false
    private var logins: org.json.JSONArray? = null   // waiting to go into the browser
    private var startUrl = ""
    private lateinit var fillBar: LinearLayout
    private lateinit var store: PasswordStore
    private lateinit var helperLine: android.widget.TextView
    private var lastPrompt = ""
    private var proxyUser = ""
    private var proxyPass = ""
    private lateinit var browserLibrary: BrowserLibrary
    private val strictBlocker by lazy { StrictBlockerLink(applicationContext) }
    private val checker = java.util.concurrent.Executors.newSingleThreadExecutor()
    private val ui = Handler(Looper.getMainLooper())
    // Blocks can start while a page is already open, for example when a schedule begins.
    private val recheck = object : Runnable { override fun run() { recheckOpenPage(tab); ui.postDelayed(this, 10_000) } }

    override fun onCreate(savedInstanceState: Bundle?) {
        Look.use(this)
        super.onCreate(savedInstanceState)
        // Only a fresh launch from the unlocked app skips the lock; a restored screen never does.
        if (savedInstanceState == null && intent.getBooleanExtra(AppLock.EXTRA_UNLOCKED, false)) AppLock.markUnlocked()
        val pid = intent.getStringExtra("profile") ?: run { finish(); return }
        val prof = Profiles(this).find(pid) ?: run { finish(); return }

        profile = prof; proxy = Profiles(this).proxy(prof)
        val dir = File(filesDir, "gecko/" + pid.replace(Regex("[^A-Za-z0-9_]"), "_")).apply { mkdirs() }
        val androidFingerprint = profile.json.optJSONObject("platform_fingerprints")?.optJSONObject("android")
        val profileSettings = androidFingerprint?.optJSONObject("settings") ?: profile.json.optJSONObject("settings") ?: JSONObject()
        val fingerprint = androidFingerprint?.optJSONObject("fingerprint") ?: profile.json.optJSONObject("fingerprint") ?: JSONObject()
        val locale = profileSettings.optString("locale", "")
        val builder = GeckoRuntimeSettings.Builder()
            .arguments(arrayOf("-profile", dir.absolutePath))
            .remoteDebuggingEnabled(false)
        if (locale.isNotBlank()) builder.locales(arrayOf(locale))

        // Network settings are handed to the engine through its start-up file, before it connects to anything.
        // With a proxy there is no direct fallback: if the proxy is down, pages fail.
        val p = proxy
        val prefs = StringBuilder("prefs:\n")
        val languages = profileSettings.optString("accept_languages", "")
        if (languages.isNotBlank()) prefs.append("  intl.accept_languages: \"$languages\"\n")
        if (fingerprint.optBoolean("resist_fingerprinting", false)) {
            prefs.append("  privacy.resistFingerprinting: true\n")
            prefs.append("  privacy.resistFingerprinting.letterboxing: true\n")
        }
        val hardware = profileSettings.optJSONObject("hardware") ?: JSONObject()
        val hardwareConcurrency = hardware.optInt("hardware_concurrency", 0)
        if (hardwareConcurrency > 0) prefs.append("  dom.maxHardwareConcurrency: $hardwareConcurrency\n")
        val webglVendor = fingerprint.optString("webgl_vendor", "")
        val webglRenderer = fingerprint.optString("webgl_renderer", "")
        if (webglVendor.isNotBlank()) prefs.append("  webgl.enable-debug-renderer-info: true\n  webgl.override-unmasked-vendor: \"$webglVendor\"\n")
        if (webglRenderer.isNotBlank()) prefs.append("  webgl.override-unmasked-renderer: \"$webglRenderer\"\n")
        when (fingerprint.optString("webrtc_policy", "default")) {
            "disable" -> prefs.append("  media.peerconnection.enabled: false\n")
            "disable_non_proxied_udp" -> prefs.append("  media.peerconnection.ice.proxy_only: true\n  media.peerconnection.ice.no_host: true\n")
        }
        if (p != null) {
            val bad = Proxy.problem(p.type, p.host, p.port, p.username, p.password)
            if (bad != null) { toast(bad); finish(); return }
            proxyUser = p.username; proxyPass = p.password
            prefs.append("  network.proxy.type: 1\n  network.proxy.failover_direct: false\n  network.proxy.allow_bypass: false\n")
            prefs.append("  media.peerconnection.ice.proxy_only: true\n")   // video calls must not go around the proxy
            if (p.type == "socks5") prefs.append("  network.proxy.socks: \"${p.host}\"\n  network.proxy.socks_port: ${p.port}\n" +
                "  network.proxy.socks_version: 5\n  network.proxy.socks_remote_dns: true\n")
            else prefs.append("  network.proxy.http: \"${p.host}\"\n  network.proxy.http_port: ${p.port}\n" +
                "  network.proxy.ssl: \"${p.host}\"\n  network.proxy.ssl_port: ${p.port}\n")
        } else prefs.append("  network.proxy.type: 5\n")
        val cfg = File(dir, "geckoview-config.yaml"); cfg.writeText(prefs.toString())
        builder.configFilePath(cfg.absolutePath)
        runtime = GeckoRuntime.create(this, builder.build())
        store = PasswordStore(this, pid)
        browserLibrary = BrowserLibrary(this, pid)
        applyHttpsOnly()

        downloads = Downloads(this); prompts.clean()
        routes = SiteRoutes(this)
        progressBar = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply { max = 100 }
        tab = Tab(null, isPrivate = profileSettings.optBoolean("private_browsing", false)).also { tabs.add(it) }
        tab.session.open(runtime!!)

        val root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setBackgroundColor(Ui.BG) }
        Ui.keepClear(root)
        val bar = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; setPadding(8, 8, 8, 8) }
        address = Ui.input(this, "Search or type a link").apply {
            imeOptions = EditorInfo.IME_ACTION_GO; textSize = 14f
            setOnEditorActionListener { _, _, _ -> go(text.toString()); true }
        }
        bar.addView(Ui.button(this, "Back", false) { if (canBack) session.goBack() },
            LinearLayout.LayoutParams(Ui.dp(this, 48), -2))
        bar.addView(Ui.button(this, "Forward", false) { session.goForward() },
            LinearLayout.LayoutParams(Ui.dp(this, 64), -2).apply { leftMargin = 4 })
        bar.addView(address, LinearLayout.LayoutParams(0, -2, 1f).apply { leftMargin = 6; rightMargin = 6 })
        bar.addView(Ui.button(this, "Reload", false) { session.reload() },
            LinearLayout.LayoutParams(Ui.dp(this, 58), -2))
        bar.addView(Ui.button(this, "Close", false) { askToClose() }, LinearLayout.LayoutParams(-2, -2))
        view = GeckoView(this)
        view.setSession(session)
        val title = Ui.text(this, prof.name, 15f, Ui.TEXT, true).apply { setPadding(24, 8, 24, 0); setSingleLine(true); ellipsize = android.text.TextUtils.TruncateAt.END }
        val titleRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        titleRow.addView(title, LinearLayout.LayoutParams(0, -2, 1f))
        tabsBtn = Ui.button(this, "Tabs 1", false) { tabsDialog() }
        titleRow.addView(tabsBtn, LinearLayout.LayoutParams(-2, -2).apply { rightMargin = 8 })
        if (!profileSettings.optBoolean("private_browsing", false)) {
            titleRow.addView(Ui.button(this, "Passwords", false) { passwordsDialog() }, LinearLayout.LayoutParams(-2, -2).apply { rightMargin = 8 })
        }
        titleRow.addView(Ui.button(this, "Menu", false) { menuDialog() }, LinearLayout.LayoutParams(-2, -2).apply { rightMargin = 8 })
        statusLine = Ui.text(this, if (proxy == null) "No proxy" else "Using this profile's proxy", 12f, Ui.MUTED).apply { setPadding(24, 0, 24, 4) }
        helperLine = Ui.text(this, if (profileSettings.optBoolean("private_browsing", false)) "Private browsing: saved login helper disabled." else "Password helper: waiting for a page...", 12f, Ui.MUTED).apply { setPadding(24, 0, 24, 4) }
        bar.setPadding(8, 8, 8, 8)
        fillBar = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; visibility = View.GONE; setPadding(8, 4, 8, 4) }
        root.addView(titleRow); root.addView(statusLine); root.addView(helperLine); root.addView(fillBar); root.addView(bar); root.addView(progressBar, LinearLayout.LayoutParams(-1, Ui.dp(this, 3)))
        buildFindBar(); root.addView(findBar)
        chrome = (0 until root.childCount).map { root.getChildAt(it) }
        root.addView(view, LinearLayout.LayoutParams(-1, 0, 1f))
        setContentView(root)

        startUrl = intent.getStringExtra("url")?.takeIf { isWeb(it) } ?: prof.startUrl.ifBlank { "https://www.google.com/" }

        // The first page waits for the adult-site filter, so nothing can open before it is ready.
        runtime!!.webExtensionController.ensureBuiltIn("resource://android/assets/strictblocker/", "strictblocker@trickster")
            .accept({ ext ->
                // Private tabs and private profiles are filtered too.
                runtime!!.webExtensionController.setAllowedInPrivateBrowsing(ext!!, true)
                    .accept({ filterReady = true; openStart() }, { toast("The adult-site filter couldn't start, so this profile was closed."); finish() })
            }, { toast("The adult-site filter couldn't start, so this profile was closed."); finish() })
        logins = if (profileSettings.optBoolean("private_browsing", false)) null else CloudSync.take(this, pid)?.let { CloudSync.forBrowser(it) }
        if (logins != null) {
            statusLine.text = "Copying saved logins..."
            Handler(Looper.getMainLooper()).postDelayed({ if (logins != null) loginsDone("The saved logins took too long, so this profile is signed out.") }, 20000)
        }
        runtime!!.webExtensionController.ensureBuiltIn("resource://android/assets/messaging/", "logins@trickster.app")
            .accept({ ext ->
                loginHelper = ext
                tabs.filterNot { it.isPrivate }.forEach { linkLoginHelper(it) }
                ext?.setMessageDelegate(object : WebExtension.MessageDelegate {
                    override fun onConnect(p: WebExtension.Port) {
                        p.setDelegate(object : WebExtension.PortDelegate {
                            override fun onPortMessage(message: Any, p2: WebExtension.Port) {
                                val m = message as? JSONObject ?: return
                                if (m.optString("type") == "done") runOnUiThread { loginsDone("Copied ${m.optInt("ok")} of ${m.optInt("total")} saved logins. This phone now keeps its own.") }
                            }
                        })
                        logins?.let { p.postMessage(JSONObject().put("type", "cookies").put("cookies", it)) }
                    }
                }, "trickster")
            }, { helperLine.text = "Password helper couldn't start." })
    }

    /** One open page. All tabs share this profile's logins and proxy. */
    private inner class Tab(var waitingUrl: String?, val openedByPage: Boolean = false, val isPrivate: Boolean = false) {
        // No user-agent override: this engine is Firefox, and claiming to be Chrome on a Mac makes
        // Google's sign-in refuse it ("browser may not be secure"). It identifies as what it is.
        private val mobilePreset = (profile.json.optJSONObject("platform_fingerprints")?.optJSONObject("android")
            ?.optJSONObject("settings") ?: profile.json.optJSONObject("settings"))
            ?.optJSONObject("screen")?.optBoolean("mobile", !DesktopSites.on(this@BrowserActivity))
            ?: !DesktopSites.on(this@BrowserActivity)
        private val desktopMode = DesktopSites.on(this@BrowserActivity) || !mobilePreset
        val session = GeckoSession(GeckoSessionSettings.Builder().usePrivateMode(isPrivate)
            .useTrackingProtection(isPrivate || browserLibrary.blockTrackers)
            .userAgentMode(if (desktopMode) GeckoSessionSettings.USER_AGENT_MODE_DESKTOP else GeckoSessionSettings.USER_AGENT_MODE_MOBILE)
            .viewportMode(if (desktopMode) GeckoSessionSettings.VIEWPORT_MODE_DESKTOP else GeckoSessionSettings.VIEWPORT_MODE_MOBILE)
            .build())
        var url = waitingUrl ?: ""
        var title = ""
        var canBack = false
        var progress = 0
        var pagePort: WebExtension.Port? = null
        var pageOrigin = ""
        val current get() = this === this@BrowserActivity.tab
        val label get() = (if (isPrivate) "Private: " else "") + title.ifBlank { url.substringAfter("://").ifBlank { "New tab" } }

        init {
            session.navigationDelegate = object : GeckoSession.NavigationDelegate {
                override fun onLocationChange(s: GeckoSession, url: String?, perms: MutableList<GeckoSession.PermissionDelegate.ContentPermission>, hasUserGesture: Boolean) {
                    if (url == null || (url == "about:blank" && waitingUrl != null)) return
                    this@Tab.url = url; title = ""
                    if (current) address.setText(if (isWeb(url)) url else "")
                    recheckOpenPage(this@Tab)   // also catches pages that change their address without loading
                    if (!isPrivate && isWeb(url)) browserLibrary.addHistory(url)
                }
                override fun onCanGoBack(s: GeckoSession, canGoBack: Boolean) { canBack = canGoBack }
                override fun onLoadRequest(s: GeckoSession, request: GeckoSession.NavigationDelegate.LoadRequest): GeckoResult<AllowOrDeny>? =
                    if (!isWeb(request.uri)) null else askStrictBlocker(this@Tab, request.uri)
                override fun onNewSession(s: GeckoSession, uri: String): GeckoResult<GeckoSession>? {
                    if (tabs.size >= MAX_TABS) { s.loadUri(uri); return null }
                    val t = Tab(null, openedByPage = true, isPrivate = isPrivate).also { it.url = uri; tabs.add(it); if (!it.isPrivate) linkLoginHelper(it) }
                    Handler(Looper.getMainLooper()).post { if (t in tabs) select(t) }
                    return GeckoResult.fromValue(t.session)   // the engine opens this one itself
                }
            }
            session.permissionDelegate = sitePermissions
            session.contentBlockingDelegate = object : ContentBlocking.Delegate {
                override fun onContentBlocked(s: GeckoSession, event: ContentBlocking.BlockEvent) { if (event.isBlocking) blocked++ }
            }
            session.progressDelegate = object : GeckoSession.ProgressDelegate {
                override fun onProgressChange(s: GeckoSession, p: Int) { progress = p; if (current) showProgress() }
            }
            session.contentDelegate = object : GeckoSession.ContentDelegate {
                override fun onTitleChange(s: GeckoSession, t: String?) { title = t ?: "" }
                override fun onCloseRequest(s: GeckoSession) { closeTab(this@Tab) }
                override fun onExternalResponse(s: GeckoSession, response: WebResponse) { downloads.offer(response) }
                override fun onFullScreen(s: GeckoSession, full: Boolean) { if (current) showFullScreen(full) }
                override fun onContextMenu(s: GeckoSession, x: Int, y: Int, e: GeckoSession.ContentDelegate.ContextElement) { if (current) pressMenu(e, isPrivate) }
                override fun onCrash(s: GeckoSession) { recover() }
                override fun onKill(s: GeckoSession) { recover() }
            }
            session.promptDelegate = prompts
        }

        /** Android may stop a page to free memory; it loads again when you look at it. */
        private fun recover() {
            waitingUrl = url.ifBlank { null }; pagePort = null
            if (current) wake()
        }

        fun wake() {
            if (!session.isOpen) { if (openedByPage && waitingUrl == null) return; session.open(runtime!!) }
            waitingUrl?.let { waitingUrl = null; session.loadUri(it) }
        }
    }

    private fun linkLoginHelper(t: Tab) {
        val ext = loginHelper ?: return
        t.session.webExtensionController.setMessageDelegate(ext, object : WebExtension.MessageDelegate {
            override fun onConnect(p: WebExtension.Port) {
                t.pagePort = p
                p.setDelegate(object : WebExtension.PortDelegate {
                    override fun onPortMessage(message: Any, p2: WebExtension.Port) {
                        val m = message as? JSONObject ?: return
                        runOnUiThread { if (t === tab) onPageMessage(m) else t.pageOrigin = m.optString("origin", t.pageOrigin) }
                    }
                    override fun onDisconnect(p2: WebExtension.Port) { if (t.pagePort === p2) t.pagePort = null }
                })
            }
        }, "trickster-page")
    }

    /** Videos and games fill the screen. Back leaves it. */
    private fun showFullScreen(on: Boolean) {
        if (on == fullScreen) return
        fullScreen = on
        val bars = androidx.core.view.WindowCompat.getInsetsController(window, view)
        if (on) {
            hidden = chrome.filter { it.visibility == View.VISIBLE }; hidden.forEach { it.visibility = View.GONE }
            bars.systemBarsBehavior = androidx.core.view.WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
            bars.hide(androidx.core.view.WindowInsetsCompat.Type.systemBars())
            window.addFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        } else {
            hidden.forEach { it.visibility = View.VISIBLE }; hidden = emptyList()
            bars.show(androidx.core.view.WindowInsetsCompat.Type.systemBars())
            window.clearFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            showProgress()
        }
    }

    /** Press and hold on a link or picture. */
    private fun pressMenu(e: GeckoSession.ContentDelegate.ContextElement, private: Boolean) {
        val link = e.linkUri?.takeIf { isWeb(it) }
        val image = e.srcUri?.takeIf { isWeb(it) && e.type == GeckoSession.ContentDelegate.ContextElement.TYPE_IMAGE }
        val rows = ArrayList<Pair<String, () -> Unit>>()
        if (link != null) {
            rows.add("Open link in new tab" to { newTab(link, private) })
            if (!private) rows.add("Open link in private tab" to { newTab(link, true) })
            rows.add("Copy link" to { copy(link) }); rows.add("Share link" to { share(link) })
        }
        if (image != null) { rows.add("Open picture in new tab" to { newTab(image, private) }); rows.add("Copy picture link" to { copy(image) }) }
        if (rows.isEmpty()) return
        AlertDialog.Builder(this).setTitle((link ?: image)!!.take(90)).setItems(rows.map { it.first }.toTypedArray()) { _, i -> rows[i].second() }
            .setNegativeButton("Cancel", null).show()
    }

    private fun copy(text: String) {
        (getSystemService(CLIPBOARD_SERVICE) as android.content.ClipboardManager).setPrimaryClip(android.content.ClipData.newPlainText("Link", text))
        toast("Copied.")
    }

    private fun share(url: String) = startActivity(android.content.Intent.createChooser(
        android.content.Intent(android.content.Intent.ACTION_SEND).setType("text/plain").putExtra(android.content.Intent.EXTRA_TEXT, url), "Share link"))

    private fun showProgress() {
        if (fullScreen) return
        progressBar.progress = tab.progress
        progressBar.visibility = if (tab.progress in 1..99) View.VISIBLE else View.GONE
    }

    private fun updateTabsButton() { tabsBtn.text = "Tabs ${tabs.size}" }

    private fun select(t: Tab) {
        if (t !== tab) {
            if (fullScreen) { tab.session.exitFullScreen(); showFullScreen(false) }
            closeFind()
            tab.session.setActive(false)
            view.releaseSession()
            tab = t
            view.setSession(t.session)
        }
        t.wake()
        t.session.setActive(true)
        address.setText(t.url)
        fillBar.visibility = View.GONE
        showProgress(); updateTabsButton()
    }

    private fun newTab(url: String, isPrivate: Boolean = profile.json.optJSONObject("settings")?.optBoolean("private_browsing", false) ?: false) {
        if (tabs.size >= MAX_TABS) { toast("Close a tab first. The limit is $MAX_TABS."); return }
        select(Tab(url, isPrivate = isPrivate).also { tabs.add(it); if (!it.isPrivate) linkLoginHelper(it) })
    }

    private fun closeTab(t: Tab) {
        val i = tabs.indexOf(t); if (i < 0) return
        if (tabs.size == 1) { newTab(startUrl) }
        tabs.remove(t)
        if (t === tab) select(tabs[minOf(i, tabs.size - 1)]) else updateTabsButton()
        t.session.close()
    }

    private fun toast(s: String) = android.widget.Toast.makeText(this, s, android.widget.Toast.LENGTH_SHORT).show()

    private fun tabsDialog() {
        val shown = tabs.toList()
        AlertDialog.Builder(this).setTitle("Tabs in this profile")
            .setItems(shown.map { (if (it === tab) "● " else "") + it.label }.toTypedArray()) { _, i -> if (shown[i] in tabs) select(shown[i]) }
            .setPositiveButton("New tab") { _, _ -> newTab(startUrl) }
            .setNegativeButton("Close this tab") { _, _ -> closeTab(tab) }
            .setNeutralButton("Done", null).show()
    }

    private fun menuDialog() {
        AlertDialog.Builder(this).setTitle("Menu")
            .setItems(arrayOf("Bookmark this page", "Bookmarks and history", "Saved tab sets", "Find in page",
                "Downloads", "Clear this profile's site data", "New private tab", "Privacy and permissions",
                "Back up this profile's browser data", "Restore a backup",
                "Choose a profile for this website", "Desktop sites: " + if (DesktopSites.on(this)) "on" else "off",
                "Go to start page", "Share this page")) { _, i ->
                when (i) {
                    0 -> bookmarkCurrentPage()
                    1 -> libraryDialog()
                    2 -> tabSetsDialog()
                    3 -> { findBar.visibility = View.VISIBLE; findText.requestFocus() }
                    4 -> try { startActivity(android.content.Intent(android.app.DownloadManager.ACTION_VIEW_DOWNLOADS)) }
                         catch (e: android.content.ActivityNotFoundException) { toast("Look in your Files app, under Downloads.") }
                    5 -> clearSiteData()
                    6 -> { newTab(startUrl, isPrivate = true); toast("Private: no history, and its logins go when all private tabs are closed.") }
                    7 -> privacyDialog()
                    8 -> askPassword("Back up bookmarks, history and tab sets", "Choose a password. Without it, the backup can't be opened. Website logins and saved passwords are not included.", true) {
                        backupPassword = it; saveFile.launch("Trickster ${profile.name.replace(Regex("[^A-Za-z0-9_-]"), "_")}.trkbackup") }
                    9 -> openFile.launch(arrayOf("*/*"))
                    10 -> routeDialog()
                    11 -> toggleDesktop()
                    12 -> session.loadUri(startUrl)
                    13 -> if (isWeb(tab.url)) share(tab.url) else toast("Open a website first.")
                }
            }.setNegativeButton("Close", null).show()
    }

    private fun tabSetsDialog() {
        val rows = browserLibrary.tabSets()
        val sets = (0 until rows.length()).mapNotNull { rows.optJSONObject(it) }
        AlertDialog.Builder(this).setTitle(if (sets.isEmpty()) "No saved tab sets yet" else "Saved tab sets")
            .setItems(sets.map { "${it.optString("name")} (${it.optJSONArray("tabs")?.length() ?: 0} tabs)" }.toTypedArray()) { _, i -> tabSetActions(sets[i]) }
            .setPositiveButton("Save open tabs") { _, _ -> saveTabSet() }
            .setNegativeButton("Close", null).show()
    }

    private fun isWeb(url: String) = url.startsWith("http://") || url.startsWith("https://")

    private fun saveTabSet() {
        val keep = tabs.filter { isWeb(it.url) && !it.isPrivate }
        if (keep.isEmpty()) { toast("Open a website first."); return }
        val list = JSONArray()
        keep.forEach { list.put(JSONObject().put("url", it.url).put("title", it.title)) }
        val active = keep.indexOf(tab).coerceAtLeast(0)
        val name = EditText(this).apply { setSingleLine(true); hint = "Name" }
        AlertDialog.Builder(this).setTitle("Save ${keep.size} open tab(s)").setView(name)
            .setMessage("Using a name you already have replaces that set.")
            .setPositiveButton("Save") { _, _ ->
                browserLibrary.saveTabSet(name.text.toString().trim().ifBlank { "Tabs" }, list, active); toast("Tabs saved.")
            }.setNegativeButton("Cancel", null).show()
    }

    private fun tabSetActions(set: JSONObject) {
        val name = set.optString("name")
        AlertDialog.Builder(this).setTitle(name).setItems(arrayOf("Open (closes the tabs open now)", "Delete")) { _, i ->
            if (i == 0) restoreTabSet(set) else { browserLibrary.removeTabSet(name); toast("Deleted.") }
        }.setNegativeButton("Cancel", null).show()
    }

    private fun restoreTabSet(set: JSONObject) {
        val rows = set.optJSONArray("tabs") ?: return
        val fresh = (0 until rows.length()).mapNotNull { rows.optJSONObject(it) }
            .filter { isWeb(it.optString("url")) }.take(MAX_TABS)
            .map { o -> Tab(o.optString("url")).also { it.title = o.optString("title") } }
        if (fresh.isEmpty()) return
        val old = tabs.toList()
        tabs.clear(); tabs.addAll(fresh); fresh.forEach { linkLoginHelper(it) }
        select(fresh[set.optInt("active").coerceIn(0, fresh.size - 1)])   // the others load when you open them
        old.forEach { it.session.close() }
    }

    private fun buildFindBar() {
        findBar = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; visibility = View.GONE; setPadding(8, 0, 8, 8) }
        findText = Ui.input(this, "Find in page").apply {
            imeOptions = EditorInfo.IME_ACTION_SEARCH; textSize = 14f
            setOnEditorActionListener { _, _, _ -> find(0); true }
        }
        findBar.addView(findText, LinearLayout.LayoutParams(0, -2, 1f).apply { rightMargin = 6 })
        findBar.addView(Ui.button(this, "Prev", false) { find(GeckoSession.FINDER_FIND_BACKWARDS) }, LinearLayout.LayoutParams(Ui.dp(this, 58), -2))
        findBar.addView(Ui.button(this, "Next", false) { find(0) }, LinearLayout.LayoutParams(Ui.dp(this, 58), -2))
        findBar.addView(Ui.button(this, "Done", false) { closeFind() }, LinearLayout.LayoutParams(Ui.dp(this, 58), -2))
    }

    private fun find(flags: Int) {
        val q = findText.text.toString(); if (q.isEmpty()) return
        session.finder.displayFlags = GeckoSession.FINDER_DISPLAY_HIGHLIGHT_ALL
        session.finder.find(q, flags).accept { r -> if (r != null && !r.found) toast("Not found on this page.") }
    }

    private fun closeFind() {
        if (findBar.visibility == View.GONE) return
        findBar.visibility = View.GONE
        if (session.isOpen) session.finder.clear()
    }

    private fun clearSiteData() {
        AlertDialog.Builder(this).setTitle("Clear this profile's site data?")
            .setMessage("This signs the profile out of every website on this phone and clears its history. Bookmarks and saved passwords are kept.")
            .setPositiveButton("Clear") { _, _ ->
                val what = StorageController.ClearFlags.COOKIES or StorageController.ClearFlags.DOM_STORAGES or
                    StorageController.ClearFlags.ALL_CACHES or StorageController.ClearFlags.AUTH_SESSIONS
                runtime!!.storageController.clearData(what).accept(
                    { browserLibrary.clearHistory(); session.reload(); toast("Site data cleared.") },
                    { toast("Couldn't clear the site data.") })
            }.setNegativeButton("Cancel", null).show()
    }

    /** Holds every page, private tabs included, until StrictBlocker has answered. */
    private fun askStrictBlocker(t: Tab, uri: String): GeckoResult<AllowOrDeny> {
        val answer = GeckoResult<AllowOrDeny>()
        checker.execute {
            val block = strictBlocker.check(uri)
            ui.post {
                val route = if (block != null || t.isPrivate) null else checkRoute(uri)
                when {
                    block != null -> { answer.complete(AllowOrDeny.DENY); t.session.loadUri(StrictBlockerLink.page(block)) }
                    route == null -> answer.complete(AllowOrDeny.ALLOW)
                    else -> route.accept({ answer.complete(it ?: AllowOrDeny.DENY) }, { answer.complete(AllowOrDeny.DENY) })
                }
            }
        }
        return answer
    }

    private fun recheckOpenPage(t: Tab) {
        val open = t.url
        if (!isWeb(open)) return
        checker.execute {
            val block = strictBlocker.check(open) ?: return@execute
            ui.post { if (t.url == open && t.session.isOpen) t.session.loadUri(StrictBlockerLink.page(block)) }
        }
    }

    /** Holds the page until you choose, so the website never loads in the wrong profile by accident. */
    private fun checkRoute(uri: String): GeckoResult<AllowOrDeny>? {
        val host = SiteRoutes.clean(hostOf(uri))
        val owner = routes.profileFor(host) ?: return null
        if (owner == profile.id || host in stayHere || isFinishing) return null
        val ownerName = Profiles(this).find(owner)?.name ?: return null
        val answer = GeckoResult<AllowOrDeny>()
        var choice = AllowOrDeny.DENY
        AlertDialog.Builder(this).setTitle("Open in another profile?")
            .setMessage("You chose to open $host in $ownerName. Switching closes this profile and the tabs open in it.")
            .setPositiveButton("Switch") { _, _ ->
                setResult(RESULT_OK, android.content.Intent().putExtra("profile", owner).putExtra("url", uri)); askToClose()
            }
            .setNegativeButton("Stay here") { _, _ -> stayHere.add(host); choice = AllowOrDeny.ALLOW }
            .setOnDismissListener { answer.complete(choice) }.show()
        return answer
    }

    private fun routeDialog() {
        if (!isWeb(tab.url)) { toast("Open a website first."); return }
        val host = SiteRoutes.clean(hostOf(tab.url))
        val now = routes.profileFor(host)
        AlertDialog.Builder(this).setTitle("$host opens in: ${now?.let { Profiles(this).find(it)?.name } ?: "any profile"}")
            .setItems(arrayOf("Always use this profile", "Always use another profile", "Use any profile")) { _, i ->
                when (i) {
                    0 -> { routes.set(host, profile.id); toast("Saved.") }
                    1 -> {
                        val others = Profiles(this).list().filter { it.id != profile.id }
                        if (others.isEmpty()) toast("You only have this profile.") else AlertDialog.Builder(this).setTitle("Which profile?")
                            .setItems(others.map { it.name }.toTypedArray()) { _, n -> routes.set(host, others[n].id); toast("$host will open in ${others[n].name}.") }
                            .setNegativeButton("Cancel", null).show()
                    }
                    2 -> { routes.all().keys.filter { host == it || host.endsWith("." + it) }.forEach { routes.set(it, null) }; toast("Saved.") }
                }
            }.setNegativeButton("Close", null).show()
    }

    private fun toggleDesktop() {
        val on = !DesktopSites.on(this); DesktopSites.set(this, on)
        tabs.forEach {
            it.session.settings.userAgentMode = if (on) GeckoSessionSettings.USER_AGENT_MODE_DESKTOP else GeckoSessionSettings.USER_AGENT_MODE_MOBILE
            it.session.settings.viewportMode = if (on) GeckoSessionSettings.VIEWPORT_MODE_DESKTOP else GeckoSessionSettings.VIEWPORT_MODE_MOBILE
        }
        session.reload(); toast(if (on) "Websites now show their computer version." else "Websites now show their phone version.")
    }

    private fun applyHttpsOnly() {
        runtime!!.settings.setAllowInsecureConnections(
            if (browserLibrary.httpsOnly) GeckoRuntimeSettings.HTTPS_ONLY else GeckoRuntimeSettings.ALLOW_ALL)
    }

    private fun privacyDialog() {
        val lib = browserLibrary
        val host = hostOf(tab.url)
        AlertDialog.Builder(this).setTitle("Privacy · ${lib.blockedTotal + blocked} trackers blocked")
            .setItems(arrayOf(
                "Block ad and tracking scripts: " + (if (lib.blockTrackers) "on" else "off"),
                "Secure (https) websites only: " + (if (lib.httpsOnly) "on" else "off"),
                "Websites allowed or blocked from my location",
                "Clear data for $host only",
                "Check this profile's connection",
                "What websites can see")) { _, i ->
                when (i) {
                    0 -> { lib.blockTrackers = !lib.blockTrackers
                        tabs.forEach { it.session.settings.setUseTrackingProtection(it.isPrivate || lib.blockTrackers) }
                        session.reload(); toast(if (lib.blockTrackers) "Tracker blocking is on." else "Tracker blocking is off.") }
                    1 -> { lib.httpsOnly = !lib.httpsOnly; applyHttpsOnly(); toast(if (lib.httpsOnly) "Only secure websites will open." else "All websites can open.") }
                    2 -> locationPermissions()
                    3 -> if (isWeb(tab.url)) runtime!!.storageController.clearDataFromHost(host, StorageController.ClearFlags.SITE_DATA).accept(
                            { session.reload(); toast("Cleared data for $host.") }, { toast("Couldn't clear it.") })
                         else toast("Open a website first.")
                    4 -> checkConnection()
                    5 -> browserInfo()
                }
            }.setNegativeButton("Close", null).show()
    }

    private fun locationPermissions() {
        val c = runtime!!.storageController
        c.allPermissions.accept { all ->
            val rows = (all ?: emptyList()).filter { it.permission == GeckoSession.PermissionDelegate.PERMISSION_GEOLOCATION }
            AlertDialog.Builder(this).setTitle(if (rows.isEmpty()) "No website has asked yet" else "Tap one to make it ask again")
                .setItems(rows.map { hostOf(it.uri) + (if (it.value == GeckoSession.PermissionDelegate.ContentPermission.VALUE_ALLOW) ": allowed" else ": blocked") }.toTypedArray()) { _, i ->
                    c.setPermission(rows[i], GeckoSession.PermissionDelegate.ContentPermission.VALUE_PROMPT); toast("It will ask next time.")
                }.setNegativeButton("Close", null).show()
        }
    }

    /** Asks an outside service which address it sees, using the same proxy as the browser. */
    private fun checkConnection() {
        toast("Checking...")
        thread {
            val text = ProxyCheck.run(proxy)
            runOnUiThread { if (!isFinishing) AlertDialog.Builder(this).setTitle("Connection").setMessage(text).setPositiveButton("Done", null).show() }
        }
    }

    /** Read-only: shows the phone's real values. */
    private fun browserInfo() {
        session.userAgent.accept { ua ->
            val d = resources.displayMetrics
            val androidConfig = profile.json.optJSONObject("platform_fingerprints")?.optJSONObject("android")
            val settings = androidConfig?.optJSONObject("settings") ?: profile.json.optJSONObject("settings") ?: JSONObject()
            val fingerprint = androidConfig?.optJSONObject("fingerprint") ?: profile.json.optJSONObject("fingerprint") ?: JSONObject()
            val configuredDevice = fingerprint.optString("device_model", "Native device")
            val expectedLocale = settings.optString("locale", "Not configured")
            val expectedTimezone = settings.optString("timezone_id", "Not configured")
            val expectedScreen = settings.optJSONObject("screen")
            val screenNote = if (expectedScreen == null) "No custom viewport selected" else
                "Selected viewport: ${expectedScreen.optInt("width")} × ${expectedScreen.optInt("height")} (device display remains ${d.widthPixels} × ${d.heightPixels})"
            val expectedCores = settings.optJSONObject("hardware")?.optInt("hardware_concurrency", 0) ?: 0
            val actualCores = Runtime.getRuntime().availableProcessors()
            val cpuNote = if (expectedCores > 0) "CPU threads: configured cap $expectedCores; device has $actualCores available (browser value needs site verification)" else "CPU threads: $actualCores available"
            val webgl = fingerprint.optString("webgl_vendor", "").let { vendor ->
                if (vendor.isBlank()) "Native WebGL" else "$vendor / ${fingerprint.optString("webgl_renderer")}"
            }
            val actualLocale = java.util.Locale.getDefault().toLanguageTag()
            val actualTimezone = java.util.TimeZone.getDefault().id
            AlertDialog.Builder(this).setTitle("Fingerprint diagnostics").setMessage(
                "GECKOVIEW RUNTIME\nBrowser: $ua\n\n" +
                "ACTUAL DEVICE VALUES\nScreen: ${d.widthPixels} × ${d.heightPixels}, density ${d.density}\n" +
                "Language: $actualLocale\nTime zone: $actualTimezone\n\n" +
                "PROFILE CONFIGURATION\nSelected device: $configuredDevice\n$screenNote\n" +
                "Configured locale: $expectedLocale ${if (expectedLocale == actualLocale) "✓" else "(not necessarily applied)"}\n" +
                "Configured timezone: $expectedTimezone ${if (expectedTimezone == actualTimezone) "✓" else "(not overridden)"}\n" +
                "$cpuNote\n" +
                "WebGL preset: $webgl\n" +
                "Built-in Gecko fingerprint resistance: ${if (fingerprint.optBoolean("resist_fingerprinting", false)) "on" else "off"}\n" +
                "Hardware cores/memory, font list and canvas/audio seeds are catalogue metadata; GeckoView does not currently apply these overrides.\n\n" +
                "The browser reports its real device and Gecko engine. A selected preset is not proof of an identical device fingerprint."
            ).setPositiveButton("Done", null).show()
        }
    }

    private fun askPassword(title: String, note: String, isNew: Boolean, then: (String) -> Unit) {
        val p = EditText(this).apply { hint = "Password"; inputType = android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD }
        AlertDialog.Builder(this).setTitle(title).setMessage(note).setView(p)
            .setPositiveButton("Continue") { _, _ ->
                val t = p.text.toString()
                if (isNew && t.length < Backup.MIN_PASSWORD) toast("Use at least ${Backup.MIN_PASSWORD} characters.") else then(t)
            }.setNegativeButton("Cancel", null).show()
    }

    private fun writeBackup(uri: android.net.Uri) {
        val password = backupPassword; backupPassword = ""
        // Android can restart this screen while the file picker is open, which loses the password.
        if (password.isEmpty()) { toast("The backup was interrupted. Please try again."); return }
        thread {
            val msg = try {
                val data = Backup.lock(browserLibrary.exportText(), password)
                (contentResolver.openOutputStream(uri, "wt") ?: error("can't write there")).use { it.write(data) }
                "Backup saved."
            } catch (e: Exception) { "Couldn't save the backup: ${e.message}" }
            runOnUiThread { toast(msg) }
        }
    }

    private fun readBackup(uri: android.net.Uri) {
        askPassword("Restore a backup", "Enter the password used for this backup. Your current bookmarks and tab sets are kept.", false) { password ->
            thread {
                val msg = try {
                    val data = (contentResolver.openInputStream(uri) ?: error("can't open that file")).use { it.readBytes() }
                    browserLibrary.importText(Backup.unlock(data, password)); "Backup restored."
                } catch (e: Exception) { e.message ?: "Couldn't restore that file." }
                runOnUiThread { applyHttpsOnly(); toast(msg) }
            }
        }
    }

    private fun askToClose() {
        if (downloads.active == 0) { finish(); return }
        AlertDialog.Builder(this).setMessage("A download is still running. Closing this profile will stop it.")
            .setPositiveButton("Close anyway") { _, _ -> finish() }
            .setNegativeButton("Keep open") { _, _ -> setResult(RESULT_CANCELED) }
            .setOnCancelListener { setResult(RESULT_CANCELED) }.show()
    }

    override fun onStart() {
        super.onStart(); AppLock.onStart(this, BrowserLockActivity::class.java)
        if (::tab.isInitialized) { ui.removeCallbacks(recheck); ui.post(recheck) }
    }
    override fun onStop() {
        if (blocked > 0) { browserLibrary.blockedTotal += blocked; blocked = 0 }
        ui.removeCallbacks(recheck)
        AppLock.onStop(); super.onStop()
    }

    private fun hostOf(origin: String) = try { java.net.URI(origin).host ?: origin } catch (e: Exception) { origin }

    private fun onPageMessage(m: JSONObject) {
        val origin = m.optString("origin")
        when (m.optString("type")) {
            "hello" -> { pageOrigin = origin; fillBar.visibility = View.GONE; helperLine.text = "Password helper: on ${hostOf(origin)}" }
            "focus" -> { pageOrigin = origin; helperLine.text = "Password helper: login box tapped on ${hostOf(origin)} (${store.forDomain(hostOf(origin)).size} saved)"; showFillBar() }
            "capture" -> if (!tab.isPrivate) {
                helperLine.text = "Password helper: saw a password typed on ${hostOf(origin)} (${m.optString("pass").length} characters, email ${if (m.optString("user").isBlank()) "not found" else "found"})"
                offerSave(origin, m.optString("user"), m.optString("pass"))
            }
        }
    }

    private fun showFillBar() {
        val logins = store.forDomain(hostOf(pageOrigin))
        fillBar.removeAllViews()
        if (logins.isEmpty()) { fillBar.visibility = View.GONE; return }
        fillBar.addView(Ui.text(this, "Tap to fill:", 12f, Ui.MUTED).apply { setPadding(8, 12, 12, 0) })
        for (l in logins) {
            fillBar.addView(Ui.button(this, l.username.ifBlank { "(no email)" }, true) { fill(l) },
                LinearLayout.LayoutParams(-2, -2).apply { rightMargin = 8 })
        }
        fillBar.visibility = View.VISIBLE
    }

    private fun fill(l: Autocomplete.LoginEntry) {
        val port = pagePort
        if (port != null) {
            port.postMessage(JSONObject().put("type", "fill").put("user", l.username).put("pass", l.password))
            return
        }
        // backup: fill by running a small script in the page
        val js = "(function(u,p){function v(e){var r=e.getBoundingClientRect();return r.width>0&&r.height>0&&!e.disabled}" +
            "function set(el,x){Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(el,x);" +
            "el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}))}" +
            "var pw=[].slice.call(document.querySelectorAll('input[type=password]')).filter(v)[0];" +
            "var us=[].slice.call(document.querySelectorAll('input[type=email],input[type=text],input[type=tel],input:not([type])')).filter(function(e){return v(e)&&!e.readOnly})[0];" +
            "if(us&&!us.value)set(us,u);if(pw)set(pw,p)})(" + JSONObject.quote(l.username) + "," + JSONObject.quote(l.password) + ")"
        session.loadUri("javascript:" + android.net.Uri.encode(js))
        helperLine.text = "Password helper: no link to the page, tried the backup fill"
    }

    private fun offerSave(origin: String, user: String, pass: String) {
        if (pass.isEmpty() || origin.isEmpty()) return
        val key = "$origin|$user|$pass"
        if (key == lastPrompt) return
        lastPrompt = key
        val have = store.forDomain(hostOf(origin)).firstOrNull { it.username == user }
        if (have != null && have.password == pass) return
        AlertDialog.Builder(this).setTitle(if (have != null) "Update saved password?" else "Save password?")
            .setMessage("${user.ifBlank { "(no email found)" }}\non ${hostOf(origin)}\n\nSaved only on this phone, in this profile.")
            .setPositiveButton(if (have != null) "Update" else "Save") { _, _ ->
                store.save(Autocomplete.LoginEntry.Builder().origin(origin).username(user).password(pass).build())
                android.widget.Toast.makeText(this, "Saved", android.widget.Toast.LENGTH_SHORT).show()
            }
            .setNegativeButton("Not now", null).show()
    }

    private fun passwordsDialog() {
        val origin = if (pageOrigin.isNotBlank()) pageOrigin else "https://" + address.text.toString().substringAfter("://").substringBefore("/")
        val host = hostOf(origin)
        val saved = store.forDomain(host)
        val items = ArrayList<String>()
        for (l in saved) items.add("Fill: " + l.username)
        items.add("Add a password for $host")
        if (saved.isNotEmpty()) items.add("Delete a saved password for $host")
        AlertDialog.Builder(this).setTitle("Passwords on this phone").setItems(items.toTypedArray()) { _, i ->
            when {
                i < saved.size -> fill(saved[i])
                i == saved.size -> addDialog(origin, host)
                else -> deleteDialog(saved)
            }
        }.show()
    }

    private fun addDialog(origin: String, host: String) {
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(48, 24, 48, 0) }
        val u = EditText(this).apply { hint = "Email or username" }
        val p = EditText(this).apply { hint = "Password"; inputType = android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD }
        box.addView(u); box.addView(p)
        AlertDialog.Builder(this).setTitle("Add a password for $host").setView(box)
            .setPositiveButton("Save") { _, _ ->
                if (u.text.isNotBlank() && p.text.isNotEmpty()) {
                    store.save(Autocomplete.LoginEntry.Builder().origin(origin).username(u.text.toString().trim()).password(p.text.toString()).build())
                    android.widget.Toast.makeText(this, "Saved", android.widget.Toast.LENGTH_SHORT).show()
                }
            }.setNegativeButton("Cancel", null).show()
    }

    private fun deleteDialog(saved: Array<Autocomplete.LoginEntry>) {
        AlertDialog.Builder(this).setTitle("Delete which one?")
            .setItems(saved.map { it.username }.toTypedArray()) { _, i -> store.delete(saved[i].origin, saved[i].username) }
            .setNegativeButton("Cancel", null).show()
    }


    private fun bookmarkCurrentPage() {
        val url = address.text.toString().trim()
        if (!url.startsWith("http://") && !url.startsWith("https://")) {
            android.widget.Toast.makeText(this, "Open a website before bookmarking.", android.widget.Toast.LENGTH_SHORT).show()
            return
        }
        val name = EditText(this).apply {
            setSingleLine(true)
            setText(url)
            setSelection(text.length)
            hint = "Bookmark name"
        }
        AlertDialog.Builder(this).setTitle("Save bookmark").setMessage(url).setView(name)
            .setPositiveButton("Save") { _, _ ->
                browserLibrary.addBookmark(url, name.text.toString().trim())
                android.widget.Toast.makeText(this, "Bookmark saved in this profile.", android.widget.Toast.LENGTH_SHORT).show()
            }
            .setNegativeButton("Cancel", null).show()
    }

    private fun libraryDialog() {
        val bookmarks = browserLibrary.bookmarks()
        val history = browserLibrary.history()
        val labels = ArrayList<String>()
        val urls = ArrayList<String>()
        for (i in 0 until bookmarks.length()) {
            val item = bookmarks.optJSONObject(i) ?: continue
            labels.add("★ " + item.optString("title", item.optString("url")))
            urls.add(item.optString("url"))
        }
        for (i in 0 until history.length()) {
            val item = history.optJSONObject(i) ?: continue
            labels.add("↗ " + item.optString("url"))
            urls.add(item.optString("url"))
        }
        AlertDialog.Builder(this).setTitle("This profile's library")
            .setItems(arrayOf("Open saved item", "Manage bookmarks", "Clear browsing history", "Share bookmarks")) { _, which ->
                when (which) {
                    0 -> if (labels.isEmpty()) {
                        android.widget.Toast.makeText(this, "No bookmarks or history yet.", android.widget.Toast.LENGTH_SHORT).show()
                    } else AlertDialog.Builder(this).setTitle("Bookmarks and recent history")
                        .setItems(labels.toTypedArray()) { _, index -> urls.getOrNull(index)?.let { session.loadUri(it) } }
                        .setNegativeButton("Close", null).show()
                    1 -> manageBookmarks()
                    2 -> AlertDialog.Builder(this).setMessage("Clear this profile's browsing history? Bookmarks and saved website logins will not be changed.")
                        .setPositiveButton("Clear") { _, _ -> browserLibrary.clearHistory(); android.widget.Toast.makeText(this, "History cleared.", android.widget.Toast.LENGTH_SHORT).show() }
                        .setNegativeButton("Cancel", null).show()
                    3 -> shareBookmarks()
                }
            }.setNegativeButton("Close", null).show()
    }

    /** Shares only bookmark titles and URLs; it never exports cookies, passwords, or profile identity. */
    private fun shareBookmarks() {
        val rows = browserLibrary.bookmarks()
        if (rows.length() == 0) {
            android.widget.Toast.makeText(this, "No bookmarks to share.", android.widget.Toast.LENGTH_SHORT).show()
            return
        }
        val text = buildString {
            append("Trickster bookmarks\n\n")
            for (i in 0 until rows.length()) {
                val item = rows.optJSONObject(i) ?: continue
                append(item.optString("title", item.optString("url")))
                append('\n')
                append(item.optString("url"))
                append("\n\n")
            }
        }.trim()
        val intent = android.content.Intent(android.content.Intent.ACTION_SEND).apply {
            type = "text/plain"
            putExtra(android.content.Intent.EXTRA_SUBJECT, "Trickster bookmarks")
            putExtra(android.content.Intent.EXTRA_TEXT, text)
        }
        startActivity(android.content.Intent.createChooser(intent, "Share bookmarks"))
    }

    private fun manageBookmarks() {
        val rows = browserLibrary.bookmarks()
        if (rows.length() == 0) {
            android.widget.Toast.makeText(this, "No bookmarks saved in this profile.", android.widget.Toast.LENGTH_SHORT).show()
            return
        }
        val items = (0 until rows.length()).mapNotNull { rows.optJSONObject(it) }
        AlertDialog.Builder(this).setTitle("Choose a bookmark")
            .setItems(items.map { it.optString("title", it.optString("url")) }.toTypedArray()) { _, index ->
                val item = items[index]
                val url = item.optString("url")
                AlertDialog.Builder(this).setTitle(item.optString("title", url))
                    .setItems(arrayOf("Open", "Rename", "Remove")) { _, action ->
                        when (action) {
                            0 -> session.loadUri(url)
                            1 -> {
                                val name = EditText(this).apply {
                                    setSingleLine(true)
                                    setText(item.optString("title", url))
                                    setSelection(text.length)
                                    hint = "Bookmark name"
                                }
                                AlertDialog.Builder(this).setTitle("Rename bookmark").setView(name)
                                    .setPositiveButton("Save") { _, _ ->
                                        browserLibrary.updateBookmarkTitle(url, name.text.toString().trim())
                                        android.widget.Toast.makeText(this, "Bookmark renamed.", android.widget.Toast.LENGTH_SHORT).show()
                                    }
                                    .setNegativeButton("Cancel", null).show()
                            }
                            2 -> AlertDialog.Builder(this).setMessage("Remove this bookmark? This will not affect browsing history or saved website logins.")
                                .setPositiveButton("Remove") { _, _ ->
                                    browserLibrary.removeBookmark(url)
                                    android.widget.Toast.makeText(this, "Bookmark removed.", android.widget.Toast.LENGTH_SHORT).show()
                                }
                                .setNegativeButton("Cancel", null).show()
                        }
                    }.setNegativeButton("Close", null).show()
            }.setNegativeButton("Close", null).show()
    }

    private fun loginsDone(text: String) { if (logins == null) return; logins = null; statusLine.text = text; openStart() }

    private fun openStart() {
        if (loaded || !filterReady || logins != null) return
        loaded = true
        session.loadUri(startUrl)
    }

    private fun go(t: String) {
        if (!loaded) return
        val s = t.trim(); if (s.isEmpty()) return
        session.loadUri(if (s.contains(" ") || !s.contains(".")) "https://www.google.com/search?q=" + java.net.URLEncoder.encode(s, "UTF-8")
                        else if (s.startsWith("http")) s else "https://$s")
    }

    override fun onKeyDown(keyCode: Int, event: KeyEvent?): Boolean {
        if (keyCode == KeyEvent.KEYCODE_BACK && fullScreen) { session.exitFullScreen(); showFullScreen(false); return true }
        if (keyCode == KeyEvent.KEYCODE_BACK && ::tab.isInitialized && canBack) { session.goBack(); return true }
        if (keyCode == KeyEvent.KEYCODE_BACK && ::tab.isInitialized) { if (tabs.size > 1) closeTab(tab) else askToClose(); return true }
        return super.onKeyDown(keyCode, event)
    }

    override fun onDestroy() {
        super.onDestroy()
        for (t in tabs) try { t.session.close() } catch (e: Exception) { }
        try { runtime?.shutdown() } catch (e: Exception) { }
        val temporary = ::profile.isInitialized && profile.json.optJSONObject("settings")?.optBoolean("temporary", false) == true
        val temporaryId = if (temporary) profile.id else ""
        // Give Gecko time to flush its data before deleting an ephemeral profile and ending the process.
        Handler(Looper.getMainLooper()).postDelayed({
            if (temporary) try { Profiles(this).delete(temporaryId) } catch (e: Exception) { }
            android.os.Process.killProcess(android.os.Process.myPid())
        }, 4000)
    }
}
