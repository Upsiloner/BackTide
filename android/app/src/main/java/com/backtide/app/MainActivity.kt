package com.backtide.app

import android.app.Activity
import android.os.Build
import android.os.Bundle
import android.view.WindowInsets
import android.webkit.JavascriptInterface
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.webkit.WebViewAssetLoader
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.json.JSONObject
import java.util.concurrent.Executors

class MainActivity : Activity() {
    private lateinit var webView: WebView
    private lateinit var pythonEntry: com.chaquo.python.PyObject
    private val requests = Executors.newSingleThreadExecutor()
    private lateinit var assetLoader: WebViewAssetLoader

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        val dataDir = getDir("backtide", MODE_PRIVATE)
        if (!dataDir.resolve("targets.json").exists()) {
            assets.open("seed/targets.json").use { input ->
                dataDir.resolve("targets.json").outputStream().use { output -> input.copyTo(output) }
            }
        }

        if (!Python.isStarted()) {
            Python.start(AndroidPlatform(applicationContext))
        }
        pythonEntry = Python.getInstance().getModule("mobile_entry")
        pythonEntry.callAttr("initialize", dataDir.absolutePath)

        webView = WebView(this)
        webView.settings.javaScriptEnabled = true
        webView.settings.domStorageEnabled = true
        webView.settings.allowFileAccess = false
        webView.settings.allowContentAccess = false
        assetLoader = WebViewAssetLoader.Builder()
            .addPathHandler("/assets/", WebViewAssetLoader.AssetsPathHandler(this))
            .build()
        webView.webViewClient = object : WebViewClient() {
            override fun shouldInterceptRequest(
                view: WebView,
                request: WebResourceRequest,
            ): WebResourceResponse? {
                return assetLoader.shouldInterceptRequest(request.url)
            }

            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                val uri = request.url
                return uri.scheme != "https" || uri.host != "appassets.androidplatform.net"
            }
        }
        webView.webChromeClient = WebChromeClient()
        webView.addJavascriptInterface(AndroidApiBridge(), "BacktideAndroid")
        webView.setOnApplyWindowInsetsListener { view, insets ->
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                val bars = insets.getInsets(WindowInsets.Type.systemBars())
                view.setPadding(bars.left, bars.top, bars.right, bars.bottom)
            } else {
                @Suppress("DEPRECATION")
                view.setPadding(
                    insets.systemWindowInsetLeft,
                    insets.systemWindowInsetTop,
                    insets.systemWindowInsetRight,
                    insets.systemWindowInsetBottom,
                )
            }
            insets
        }
        setContentView(webView)
        webView.loadUrl("https://appassets.androidplatform.net/assets/www/index.html")
    }

    override fun onDestroy() {
        if (::webView.isInitialized) {
            webView.removeJavascriptInterface("BacktideAndroid")
            webView.destroy()
        }
        requests.shutdown()
        super.onDestroy()
    }

    private inner class AndroidApiBridge {
        @JavascriptInterface
        fun request(id: String, requestJson: String) {
            val requestId = id.toLongOrNull() ?: return
            requests.execute {
                val response = try {
                    pythonEntry.callAttr("dispatch_json", requestJson).toString()
                } catch (error: Exception) {
                    JSONObject()
                        .put("status", 500)
                        .put("data", JSONObject().put("error", error.message ?: "Python 调用失败"))
                        .toString()
                }
                runOnUiThread {
                    if (::webView.isInitialized) {
                        val safeResponse = JSONObject.quote(response)
                        webView.evaluateJavascript("window.__backtideResolve && window.__backtideResolve($requestId, $safeResponse)", null)
                    }
                }
            }
        }
    }
}
