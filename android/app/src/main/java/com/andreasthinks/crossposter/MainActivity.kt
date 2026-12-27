package com.andreasthinks.crossposter

import android.Manifest
import android.annotation.SuppressLint
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Intent
import android.content.res.Configuration
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Message
import android.util.Log
import android.view.Gravity
import android.webkit.JavascriptInterface
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import android.app.AlertDialog
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import kotlin.concurrent.thread

/** The app's one screen: a WebView onto the Python server running in this process. */
class MainActivity : ComponentActivity() {
    companion object {
        const val EXTRA_PATH = "path"
    }

    private val base = "http://127.0.0.1:$PORT"
    private lateinit var web: WebView
    private lateinit var status: TextView
    private lateinit var root: FrameLayout
    private var ready = false
    private var pendingPath: String? = null
    private var fileCallback: ValueCallback<Array<Uri>>? = null

    private val pickFiles = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        fileCallback?.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(result.resultCode, result.data))
        fileCallback = null
    }
    private val askNotifications = registerForActivityResult(ActivityResultContracts.RequestPermission()) {}
    private val createBackup = registerForActivityResult(ActivityResultContracts.CreateDocument("application/json")) { uri ->
        if (uri != null) runCatching { BackupRestore.exportDatabase(java.io.File(filesDir, "broadsheet.sqlite"), contentResolver, uri) }
            .onFailure { status.visibility = android.view.View.VISIBLE; status.text = "Backup failed: ${it.message}" }
    }
    private val restoreBackup = registerForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) runCatching { BackupRestore.stageRestore(java.io.File(filesDir, "broadsheet.sqlite"), contentResolver, uri) }
            .onSuccess { status.visibility = android.view.View.VISIBLE; status.text = "Restore validated and staged. Restart Broadsheet to apply it." }
            .onFailure { status.visibility = android.view.View.VISIBLE; status.text = "Restore failed: ${it.message}" }
    }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        web = WebView(this)
        status = TextView(this).apply { text = getString(R.string.starting); gravity = Gravity.CENTER; setTextColor(getColor(R.color.pickmix_text)) }
        root = FrameLayout(this).apply {
            setBackgroundColor(getColor(R.color.pickmix_bg))
            addView(web)
            addView(status)
            addView(android.widget.LinearLayout(this).apply {
                orientation = android.widget.LinearLayout.HORIZONTAL
                addView(android.widget.Button(this@MainActivity).apply { text = "Back up"; setOnClickListener { AlertDialog.Builder(this@MainActivity).setMessage(R.string.backup_warning).setNegativeButton("Cancel", null).setPositiveButton("Continue") { _, _ -> createBackup.launch("broadsheet-backup.json") }.show() } })
                addView(android.widget.Button(this@MainActivity).apply { text = "Restore"; setOnClickListener { AlertDialog.Builder(this@MainActivity).setMessage(R.string.backup_warning).setNegativeButton("Cancel", null).setPositiveButton("Choose backup") { _, _ -> restoreBackup.launch(arrayOf("application/json", "text/*", "application/octet-stream")) }.show() } })
            }, FrameLayout.LayoutParams(-2, -2, Gravity.BOTTOM or Gravity.CENTER_HORIZONTAL))
        }
        ViewCompat.setOnApplyWindowInsetsListener(root) { v, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.ime())
            v.setPadding(bars.left, bars.top, bars.right, bars.bottom)
            WindowInsetsCompat.CONSUMED
        }
        setContentView(root)
        paintBars(isNight())

        web.setDownloadListener { _, _, _, _, _ -> }
        web.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            setSupportMultipleWindows(true)
        }
        web.addJavascriptInterface(LinkBridge(), "PickmixAndroid")
        web.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                val url = request.url
                if (url.scheme == "http" || url.scheme == "https") return false  // sign-in pages stay in the app
                openExternally(url)
                return true
            }

            override fun onPageFinished(view: WebView, url: String) {
                status.visibility = android.view.View.GONE
                pendingPath?.let { pendingPath = null; view.loadUrl(base + it) }
            }
        }
        web.webChromeClient = object : WebChromeClient() {
            // Links marked target=_blank (posts, profiles, link cards) open in the browser.
            override fun onCreateWindow(view: WebView, isDialog: Boolean, isUserGesture: Boolean, resultMsg: Message): Boolean {
                val catcher = WebView(this@MainActivity)
                catcher.webViewClient = object : WebViewClient() {
                    override fun shouldOverrideUrlLoading(v: WebView, request: WebResourceRequest): Boolean {
                        openExternally(request.url)
                        v.destroy()
                        return true
                    }
                }
                (resultMsg.obj as WebView.WebViewTransport).webView = catcher
                resultMsg.sendToTarget()
                return true
            }

            override fun onShowFileChooser(view: WebView, callback: ValueCallback<Array<Uri>>, params: FileChooserParams): Boolean {
                fileCallback?.onReceiveValue(null)
                fileCallback = callback
                return try {
                    pickFiles.launch(params.createIntent()); true
                } catch (e: Exception) {
                    fileCallback = null; false
                }
            }
        }
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (web.canGoBack()) web.goBack() else finish()
            }
        })

        pendingPath = intent.getStringExtra(EXTRA_PATH)
        if (Build.VERSION.SDK_INT >= 33) askNotifications.launch(Manifest.permission.POST_NOTIFICATIONS)

        thread(name = "start-python") {
            try {
                val token = startPython(this).getModule("crossposter_android")
                    .callAttr("start", filesDir.absolutePath, PORT, Notifier(this)).toString()
                runOnUiThread {
                    ready = true
                    web.loadUrl("$base/login/desktop?token=" + Uri.encode(token))
                }
            } catch (e: Exception) {
                Log.e("crossposter", "start failed", e)
                runOnUiThread { status.text = "Pickmix couldn't start:\n${e.message}" }
            }
        }
    }

    private fun isNight() =
        (resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES

    /** Colours the strips behind the status bar and the gesture bar like the page, with icons that show up on it. */
    @Suppress("DEPRECATION")
    private fun paintBars(dark: Boolean) {
        val bg = Color.parseColor(if (dark) "#1b1322" else "#ffc2d6")
        root.setBackgroundColor(bg)
        window.statusBarColor = bg  // only used before Android 15; from 15 the bars are see-through onto root
        window.navigationBarColor = bg
        WindowCompat.getInsetsController(window, root).apply {
            isAppearanceLightStatusBars = !dark
            isAppearanceLightNavigationBars = !dark
        }
    }

    // The phone switched between light and dark while Pickmix was open (uiMode is in configChanges, so the activity
    // stays put): tell the page, which follows the phone unless Settings › Appearance says otherwise.
    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        web.evaluateJavascript("window.pickmixDeviceTheme && window.pickmixDeviceTheme()", null)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        val path = intent.getStringExtra(EXTRA_PATH) ?: return
        if (ready) web.loadUrl(base + path) else pendingPath = path
    }

    /** Lets a post's Share menu copy its link and open Android's share sheet, which a WebView can't do on its own.
     *  Only answers Pickmix's own pages, never a sign-in page that happens to be open in the WebView. */
    inner class LinkBridge {
        /** Whether the phone is in dark mode. A WebView doesn't always pass that on to the page. */
        @JavascriptInterface
        fun night(): Boolean = isNight()

        /** The colours the page settled on, for the status bar and gesture bar around it. */
        @JavascriptInterface
        fun bars(dark: Boolean) = runOnUiThread {
            if (web.url?.startsWith(base) != true) return@runOnUiThread
            paintBars(dark)
        }

        @JavascriptInterface
        fun copy(text: String) = runOnUiThread {
            if (web.url?.startsWith(base) != true) return@runOnUiThread
            (getSystemService(CLIPBOARD_SERVICE) as ClipboardManager).setPrimaryClip(ClipData.newPlainText("Post link", text))
        }

        @JavascriptInterface
        fun share(text: String) = runOnUiThread {
            if (web.url?.startsWith(base) != true) return@runOnUiThread
            val send = Intent(Intent.ACTION_SEND).apply { type = "text/plain"; putExtra(Intent.EXTRA_TEXT, text) }
            try {
                startActivity(Intent.createChooser(send, null))
            } catch (e: Exception) {
                Log.w("crossposter", "no app to share with")
            }
        }
    }

    private fun openExternally(uri: Uri) {
        try {
            startActivity(Intent(Intent.ACTION_VIEW, uri))
        } catch (e: Exception) {
            Log.w("crossposter", "no app for $uri")
        }
    }
}
