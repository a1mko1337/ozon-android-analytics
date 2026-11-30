package com.ozonanalytics.app;

import android.app.Activity;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.View;
import android.webkit.WebChromeClient;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;
import java.net.HttpURLConnection;
import java.net.URL;

public class MainActivity extends Activity {
    private WebView web;
    private final Handler ui = new Handler(Looper.getMainLooper());
    private volatile String lastError = null;

    private static final String MOBILE_FIX = """
        (function(){
          var st=document.createElement('style');
          st.textContent='html,body{height:auto!important;min-height:100%!important;overflow-y:auto!important;-webkit-overflow-scrolling:touch!important;overscroll-behavior-y:contain!important;}body *{scrollbar-width:thin;scrollbar-color:rgba(56,189,248,.5) rgba(255,255,255,.05);}::-webkit-scrollbar{width:6px;height:6px;}::-webkit-scrollbar-track{background:rgba(255,255,255,.05);}::-webkit-scrollbar-thumb{background:rgba(56,189,248,.5);border-radius:3px;}::-webkit-scrollbar-thumb:hover{background:rgba(56,189,248,.8);}';
          document.head.appendChild(st);
          function fix(){
            var all=document.querySelectorAll('body *');
            for(var i=0;i<all.length;i++){
              var el=all[i], cs=getComputedStyle(el);
              if(el.scrollHeight>el.clientHeight+4 && (cs.overflowY==='hidden'||cs.overflowY==='clip'||cs.position==='fixed')){
                el.style.overflowY='auto';
                el.style.webkitOverflowScrolling='touch';
                el.style.touchAction='pan-y';
              }
            }
            document.documentElement.style.height='auto';
            document.body.style.height='auto';
            document.body.style.overflowY='auto';
            document.body.style.touchAction='pan-y';
          }
          fix(); setTimeout(fix,600); setTimeout(fix,2000);
          new MutationObserver(function(){fix();}).observe(document.body,{childList:true,subtree:true});
          document.querySelectorAll('button,a,.btn,[onclick]').forEach(function(e){
            var t=(e.textContent||'')+' '+(e.getAttribute('onclick')||'');
            if(/печать|штрихкод|print/i.test(t)) e.style.display='none';
          });
        })();
        """;

    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        web = new WebView(this);
        setContentView(web);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setDomStorageEnabled(true);
        web.setVerticalScrollBarEnabled(true);
        web.setHorizontalScrollBarEnabled(true);
        web.setOverScrollMode(View.OVER_SCROLL_IF_CONTENT_SCROLLS);
        web.setWebChromeClient(new WebChromeClient());
        web.setWebViewClient(new WebViewClient() {
            @Override public void onPageFinished(WebView v, String url) {
                v.evaluateJavascript(MOBILE_FIX, null);
            }
        });
        show("Zapusk servera... podozhdite");
        final android.content.Context ctx = getApplicationContext();
        final String root = getFilesDir().getAbsolutePath();
        new Thread(new Runnable() { public void run() {
            try {
                if (!Python.isStarted()) Python.start(new AndroidPlatform(ctx));
                Python.getInstance().getModule("server_mobile").callAttr("start", root, ctx);
            } catch (Throwable t) {
                lastError = android.util.Log.getStackTraceString(t);
                try { DownloadsBridge.save(ctx, "log.txt", lastError.getBytes("UTF-8")); } catch (Exception ignored) {}
            }
        }}).start();
        new Thread(new Runnable() { public void run() {
            for (int i = 0; i < 90; i++) {
                if (lastError != null) { showError(); return; }
                if (up()) {
                    ui.post(new Runnable() { public void run() { web.loadUrl("http://127.0.0.1:8000/"); }});
                    return;
                }
                try { Thread.sleep(1000); } catch (InterruptedException ignored) {}
            }
            showError();
        }}).start();
    }

    private boolean up() {
        try {
            HttpURLConnection c = (HttpURLConnection) new URL("http://127.0.0.1:8000/").openConnection();
            c.setConnectTimeout(1500); c.setReadTimeout(1500);
            int code = c.getResponseCode();
            c.disconnect();
            return code == 200;
        } catch (Exception e) { return false; }
    }

    private void showError() {
        ui.post(new Runnable() { public void run() {
            String msg = lastError != null ? lastError
                : "Server ne zapustilsya za 90 sekund. Log: Download/OzonAnalytics/log.txt";
            show("OSHIBKA ZAPUSKA:\n\n" + msg);
        }});
    }

    private void show(final String text) {
        ui.post(new Runnable() { public void run() {
            String html = "<html><body style='font-family:monospace;white-space:pre-wrap;padding:12px'>"
                + android.text.TextUtils.htmlEncode(text) + "</body></html>";
            web.loadDataWithBaseURL(null, html, "text/html", "utf-8", null);
        }});
    }

    @Override public void onBackPressed() {
        if (web.canGoBack()) web.goBack(); else super.onBackPressed();
    }
}
