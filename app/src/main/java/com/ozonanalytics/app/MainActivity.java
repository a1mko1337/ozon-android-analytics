
package com.ozonanalytics.app;
import android.app.Activity;
import android.os.Bundle;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.webkit.WebChromeClient;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;
public class MainActivity extends Activity {
    private WebView web;
    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        web = new WebView(this);
        setContentView(web);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setDomStorageEnabled(true);
        web.setWebChromeClient(new WebChromeClient());
        web.setWebViewClient(new WebViewClient() {
            @Override public void onPageFinished(WebView v, String url) {
                v.evaluateJavascript(
                    "document.querySelectorAll('button,a,.btn,[onclick]').forEach(function(e){" +
                    "var t=(e.textContent||'')+' '+(e.getAttribute('onclick')||'');" +
                    "if(/печать|штрихкод|print/i.test(t)) e.style.display='none';});", null);
            }
        });
        if (!Python.isStarted()) Python.start(new AndroidPlatform(this));
        final String root = getFilesDir().getAbsolutePath();
        new Thread(new Runnable() { public void run() {
            try {
                Python.getInstance().getModule("server_mobile").callAttr("start", root, getApplicationContext());
            } catch (Throwable t) {
                android.util.Log.e("OZON", "server fail", t);
            }
        }}).start();
        web.postDelayed(new Runnable() { public void run() {
            web.loadUrl("http://127.0.0.1:8000/");
        }}, 6000);
    }
    @Override public void onBackPressed() {
        if (web.canGoBack()) web.goBack(); else super.onBackPressed();
    }
}
