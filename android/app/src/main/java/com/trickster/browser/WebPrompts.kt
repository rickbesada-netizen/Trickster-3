package com.trickster.browser

import android.app.DatePickerDialog
import android.app.TimePickerDialog
import android.content.Intent
import android.net.Uri
import android.provider.OpenableColumns
import android.text.InputType
import android.widget.EditText
import android.widget.LinearLayout
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import org.mozilla.geckoview.AllowOrDeny
import org.mozilla.geckoview.GeckoResult
import org.mozilla.geckoview.GeckoSession
import org.mozilla.geckoview.GeckoSession.PromptDelegate
import org.mozilla.geckoview.GeckoSession.PromptDelegate.PromptResponse
import java.io.File
import kotlin.concurrent.thread

/**
 * Everything a website can ask you: messages, yes/no questions, dropdown lists, dates, sign-in boxes
 * and file uploads. The engine shows none of these by itself, so without this they silently do nothing.
 */
class WebPrompts(private val activity: AppCompatActivity, private val proxyLogin: () -> Pair<String, String>) : PromptDelegate {
    private var upload: PromptDelegate.FilePrompt? = null
    private var uploadAnswer: GeckoResult<PromptResponse>? = null
    private val folder get() = File(activity.cacheDir, "uploads")
    private val pick = activity.registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { r ->
        val data = r.data
        val clip = data?.clipData
        val uris = when {
            r.resultCode != android.app.Activity.RESULT_OK -> emptyList()
            clip != null -> (0 until clip.itemCount).mapNotNull { clip.getItemAt(it).uri }
            else -> listOfNotNull(data?.data)
        }
        finishUpload(uris)
    }

    /** Uploaded files are copied here first. Call when the profile opens, to clear old ones. */
    fun clean() { folder.deleteRecursively() }

    /** Shows a box and answers exactly once, however it is closed. */
    private fun show(prompt: PromptDelegate.BasePrompt, build: (AlertDialog.Builder, (PromptResponse) -> Unit) -> Unit): GeckoResult<PromptResponse> {
        val result = GeckoResult<PromptResponse>()
        if (activity.isFinishing || activity.isDestroyed) return GeckoResult.fromValue(prompt.dismiss())
        var answered = false
        val answer = { r: PromptResponse -> if (!answered) { answered = true; result.complete(r) } }
        val box = AlertDialog.Builder(activity)
        if (!prompt.title.isNullOrBlank()) box.setTitle(prompt.title)
        build(box, answer)
        box.setOnDismissListener { if (!answered) answer(prompt.dismiss()) }.show()
        return result
    }

    private fun pad(v: android.view.View) = LinearLayout(activity).apply {
        orientation = LinearLayout.VERTICAL; setPadding(Ui.dp(context, 22), Ui.dp(context, 8), Ui.dp(context, 22), 0); addView(v, LinearLayout.LayoutParams(-1, -2)) }

    override fun onAlertPrompt(s: GeckoSession, p: PromptDelegate.AlertPrompt) =
        show(p) { b, _ -> b.setMessage(p.message).setPositiveButton("OK", null) }

    override fun onButtonPrompt(s: GeckoSession, p: PromptDelegate.ButtonPrompt) = show(p) { b, answer ->
        b.setMessage(p.message)
            .setPositiveButton("OK") { _, _ -> answer(p.confirm(PromptDelegate.ButtonPrompt.Type.POSITIVE)) }
            .setNegativeButton("Cancel") { _, _ -> answer(p.confirm(PromptDelegate.ButtonPrompt.Type.NEGATIVE)) }
    }

    override fun onTextPrompt(s: GeckoSession, p: PromptDelegate.TextPrompt) = show(p) { b, answer ->
        val e = EditText(activity).apply { setText(p.defaultValue ?: "") }
        b.setMessage(p.message).setView(pad(e)).setPositiveButton("OK") { _, _ -> answer(p.confirm(e.text.toString())) }.setNegativeButton("Cancel", null)
    }

    override fun onBeforeUnloadPrompt(s: GeckoSession, p: PromptDelegate.BeforeUnloadPrompt): GeckoResult<PromptResponse>? = show(p) { b, answer ->
        b.setTitle("Leave this page?").setMessage("Anything you typed here may be lost.")
            .setPositiveButton("Leave") { _, _ -> answer(p.confirm(AllowOrDeny.ALLOW)!!) }.setNegativeButton("Stay") { _, _ -> answer(p.confirm(AllowOrDeny.DENY)!!) }
    }

    override fun onRepostConfirmPrompt(s: GeckoSession, p: PromptDelegate.RepostConfirmPrompt): GeckoResult<PromptResponse>? = show(p) { b, answer ->
        b.setTitle("Send the form again?").setMessage("Reloading repeats what you last sent, such as an order or a message.")
            .setPositiveButton("Send again") { _, _ -> answer(p.confirm(AllowOrDeny.ALLOW)!!) }.setNegativeButton("Cancel") { _, _ -> answer(p.confirm(AllowOrDeny.DENY)!!) }
    }

    override fun onPopupPrompt(s: GeckoSession, p: PromptDelegate.PopupPrompt): GeckoResult<PromptResponse> = show(p) { b, answer ->
        b.setTitle("Open a pop-up?").setMessage(p.targetUri ?: "This website wants to open another page.")
            .setPositiveButton("Open") { _, _ -> answer(p.confirm(AllowOrDeny.ALLOW)) }.setNegativeButton("Block") { _, _ -> answer(p.confirm(AllowOrDeny.DENY)) }
    }

    /** Dropdown lists, and lists where you can choose several. */
    override fun onChoicePrompt(s: GeckoSession, p: PromptDelegate.ChoicePrompt): GeckoResult<PromptResponse> {
        val rows = ArrayList<PromptDelegate.ChoicePrompt.Choice>(); val names = ArrayList<String>()
        fun add(list: Array<PromptDelegate.ChoicePrompt.Choice>, group: String) {
            for (c in list) {
                val inner = c.items
                if (inner != null) add(inner, c.label + ": ")
                else if (!c.separator && !c.disabled) { rows.add(c); names.add(group + c.label) }
            }
        }
        add(p.choices, "")
        return show(p) { b, answer ->
            if (!p.message.isNullOrBlank() && p.title.isNullOrBlank()) b.setTitle(p.message)
            if (p.type == PromptDelegate.ChoicePrompt.Type.MULTIPLE) {
                val on = BooleanArray(rows.size) { rows[it].selected }
                b.setMultiChoiceItems(names.toTypedArray(), on) { _, i, v -> on[i] = v }
                    .setPositiveButton("Done") { _, _ -> answer(p.confirm(rows.filterIndexed { i, _ -> on[i] }.map { it.id }.toTypedArray())) }
            } else b.setSingleChoiceItems(names.toTypedArray(), rows.indexOfFirst { it.selected }) { d, i -> answer(p.confirm(rows[i].id)); d.dismiss() }
            b.setNegativeButton("Cancel", null)
        }
    }

    override fun onDateTimePrompt(s: GeckoSession, p: PromptDelegate.DateTimePrompt): GeckoResult<PromptResponse> {
        val type = PromptDelegate.DateTimePrompt.Type.DATE; val time = PromptDelegate.DateTimePrompt.Type.TIME; val both = PromptDelegate.DateTimePrompt.Type.DATETIME_LOCAL
        if (p.type != type && p.type != time && p.type != both) {   // month and week: typed in the website's own format
            val sample = if (p.type == PromptDelegate.DateTimePrompt.Type.MONTH) "2026-12" else "2026-W51"
            return show(p) { b, answer ->
                val e = EditText(activity).apply { setText(p.defaultValue ?: ""); hint = sample }
                b.setMessage("Type it like this: $sample").setView(pad(e)).setPositiveButton("OK") { _, _ -> answer(p.confirm(e.text.toString().trim())) }.setNegativeButton("Cancel", null)
            }
        }
        val result = GeckoResult<PromptResponse>()
        if (activity.isFinishing || activity.isDestroyed) return GeckoResult.fromValue(p.dismiss())
        var done = false
        fun finish(v: String?) { if (!done) { done = true; result.complete(if (v == null) p.dismiss() else p.confirm(v)) } }
        val now = java.time.LocalDateTime.now(); val old = p.defaultValue ?: ""
        val day = try { java.time.LocalDate.parse(old.substringBefore('T')) } catch (e: Exception) { now.toLocalDate() }
        val clock = try { java.time.LocalTime.parse(old.substringAfter('T')) } catch (e: Exception) { now.toLocalTime() }
        fun askTime(prefix: String) {
            var picked = false
            TimePickerDialog(activity, { _, h, m -> picked = true; finish(prefix + "%02d:%02d".format(java.util.Locale.ROOT, h, m)) }, clock.hour, clock.minute, android.text.format.DateFormat.is24HourFormat(activity))
                .apply { setOnDismissListener { if (!picked) finish(null) }; show() }
        }
        if (p.type == time) askTime("") else {
            var picked = false
            DatePickerDialog(activity, { _, y, m, d ->
                picked = true
                val date = "%04d-%02d-%02d".format(java.util.Locale.ROOT, y, m + 1, d)
                if (p.type == both) askTime(date + "T") else finish(date)
            }, day.year, day.monthValue - 1, day.dayOfMonth).apply { setOnDismissListener { if (!picked) finish(null) }; show() }
        }
        return result
    }

    override fun onAuthPrompt(s: GeckoSession, p: PromptDelegate.AuthPrompt): GeckoResult<PromptResponse> {
        // The proxy's password is only for the proxy, never for a website that asks for one.
        val fromProxy = p.authOptions.flags and PromptDelegate.AuthPrompt.AuthOptions.Flags.PROXY != 0
        if (fromProxy) {
            val (user, pass) = proxyLogin()
            return GeckoResult.fromValue(if (user.isNotEmpty()) p.confirm(user, pass) else p.dismiss())
        }
        return show(p) { b, answer ->
            val user = EditText(activity).apply { hint = "Username"; setText(p.authOptions.username ?: "") }
            val pass = EditText(activity).apply { hint = "Password"; inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD }
            val both = LinearLayout(activity).apply { orientation = LinearLayout.VERTICAL; addView(user); addView(pass) }
            b.setTitle("This website needs a login").setMessage(p.message ?: p.authOptions.uri).setView(pad(both))
                .setPositiveButton("Sign in") { _, _ -> answer(p.confirm(user.text.toString(), pass.text.toString())) }.setNegativeButton("Cancel", null)
        }
    }

    override fun onFilePrompt(s: GeckoSession, p: PromptDelegate.FilePrompt): GeckoResult<PromptResponse> {
        if (uploadAnswer != null || p.type == PromptDelegate.FilePrompt.Type.FOLDER) return GeckoResult.fromValue(p.dismiss())
        val types = (p.mimeTypes ?: emptyArray()).mapNotNull { t ->
            if (t.startsWith(".")) android.webkit.MimeTypeMap.getSingleton().getMimeTypeFromExtension(t.drop(1).lowercase()) else t.takeIf { '/' in it } }.distinct()
        val ask = Intent(Intent.ACTION_GET_CONTENT).addCategory(Intent.CATEGORY_OPENABLE).setType(types.singleOrNull() ?: "*/*")
            .putExtra(Intent.EXTRA_ALLOW_MULTIPLE, p.type == PromptDelegate.FilePrompt.Type.MULTIPLE)
        if (types.size > 1) ask.putExtra(Intent.EXTRA_MIME_TYPES, types.toTypedArray())
        val answer = GeckoResult<PromptResponse>()
        upload = p; uploadAnswer = answer
        try { pick.launch(Intent.createChooser(ask, "Choose a file to upload")) }
        catch (e: android.content.ActivityNotFoundException) { finishUpload(emptyList()) }
        return answer
    }

    private fun finishUpload(uris: List<Uri>) {
        val p = upload; val answer = uploadAnswer; upload = null; uploadAnswer = null
        if (p == null || answer == null) return
        if (uris.isEmpty()) { answer.complete(p.dismiss()); return }
        thread {
            val files = try { uris.map { copy(it) } } catch (e: Exception) { null }
            activity.runOnUiThread {
                if (files == null) {
                    android.widget.Toast.makeText(activity, "Couldn't read that file.", android.widget.Toast.LENGTH_LONG).show(); answer.complete(p.dismiss())
                } else answer.complete(if (files.size == 1) p.confirm(activity, files[0]) else p.confirm(activity, files.toTypedArray()))
            }
        }
    }

    /** The engine needs a real file, so make a private copy with the same name. */
    private fun copy(uri: Uri): Uri {
        val shown = activity.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { if (it.moveToFirst()) it.getString(0) else null }
        val name = (shown ?: "file").replace(Regex("[/\\\\\\u0000]"), "_").trim('.', ' ').ifEmpty { "file" }
        val target = File(File(folder, java.util.UUID.randomUUID().toString()).apply { mkdirs() }, name)
        (activity.contentResolver.openInputStream(uri) ?: error("unreadable")).use { i -> target.outputStream().use { i.copyTo(it) } }
        return Uri.fromFile(target)
    }
}
