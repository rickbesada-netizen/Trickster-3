package com.trickster.browser;

import android.app.Activity;
import android.os.Bundle;
import android.view.ViewGroup;
import android.view.inputmethod.EditorInfo;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;

import org.mozilla.geckoview.GeckoRuntime;
import org.mozilla.geckoview.GeckoSession;
import org.mozilla.geckoview.GeckoView;

import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;

public final class MainActivity extends Activity {
    // GeckoRuntime is process-scoped. Do not create/shut it down on every Activity recreation.
    private static GeckoRuntime sharedRuntime;

    private GeckoSession session;
    private EditText addressBar;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        if (sharedRuntime == null) {
            sharedRuntime = GeckoRuntime.create(getApplicationContext());
        }
        session = new GeckoSession();
        session.setContentDelegate(new GeckoSession.ContentDelegate() {});
        session.open(sharedRuntime);

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);

        LinearLayout controls = new LinearLayout(this);
        controls.setOrientation(LinearLayout.HORIZONTAL);

        addressBar = new EditText(this);
        addressBar.setSingleLine(true);
        addressBar.setText("https://www.mozilla.org/");
        addressBar.setHint("Search or enter address");
        addressBar.setImeOptions(EditorInfo.IME_ACTION_GO);
        controls.addView(addressBar, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));

        Button go = new Button(this);
        go.setText("Go");
        go.setOnClickListener(view -> navigate());
        controls.addView(go);

        addressBar.setOnEditorActionListener((view, actionId, event) -> {
            if (actionId == EditorInfo.IME_ACTION_GO) {
                navigate();
                return true;
            }
            return false;
        });

        GeckoView geckoView = new GeckoView(this);
        geckoView.setSession(session);

        root.addView(controls, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        root.addView(geckoView, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1));

        setContentView(root);
        session.loadUri("https://www.mozilla.org/");
    }

    private void navigate() {
        String value = addressBar.getText().toString().trim();
        if (value.isEmpty()) return;

        String uri;
        if (value.contains("://")) {
            uri = value;
        } else if (!value.contains(" ") && value.contains(".")) {
            uri = "https://" + value;
        } else {
            uri = "https://www.google.com/search?q="
                    + URLEncoder.encode(value, StandardCharsets.UTF_8);
        }
        session.loadUri(uri);
    }

    @Override
    protected void onDestroy() {
        if (session != null) {
            session.close();
            session = null;
        }
        // The shared GeckoRuntime remains alive for the process lifetime.
        super.onDestroy();
    }
}
