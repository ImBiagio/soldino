package it.inoo.soldino;

import android.app.Activity;
import android.appwidget.AppWidgetManager;
import android.content.ComponentName;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.view.View;
import android.widget.Button;
import android.widget.EditText;
import android.widget.TextView;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.IOException;

/** Collega il telefono: il codice dell'Account diventa il token del widget. */
public class LinkActivity extends Activity {
    private EditText code;
    private TextView help;
    private Button button;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        setContentView(R.layout.link);
        code = findViewById(R.id.code);
        help = findViewById(R.id.help);
        button = findViewById(R.id.button);
        button.setOnClickListener(view -> link());
        fill(getIntent());
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        fill(intent);
    }

    /** Il link riempie soltanto: collegare lo decide chi tocca il tasto. */
    private void fill(Intent intent) {
        Uri uri = intent.getData();
        String value = uri == null ? null : uri.getQueryParameter("code");
        if (value != null) code.setText(value);
    }

    private void link() {
        String value = code.getText().toString().trim();
        if (value.isEmpty()) return;
        button.setEnabled(false);
        help.setText(R.string.link_working);
        new Thread(() -> {
            int message;
            try {
                Api.Reply reply = Api.link(value);
                if (reply.ok()) {
                    new Store(this).link(new JSONObject(reply.body).getString("token"));
                    Sync.run(this);
                    runOnUiThread(this::done);
                    return;
                }
                message = reply.status == 400 ? R.string.link_bad : R.string.link_offline;
            } catch (IOException | JSONException e) {
                message = R.string.link_offline;
            }
            int shown = message;
            runOnUiThread(() -> {
                help.setText(shown);
                button.setEnabled(true);
            });
        }).start();
    }

    private void done() {
        help.setText(R.string.link_done);
        code.setVisibility(View.GONE);
        AppWidgetManager manager = AppWidgetManager.getInstance(this);
        if (!manager.isRequestPinAppWidgetSupported()) {
            button.setVisibility(View.GONE);
            return;
        }
        button.setEnabled(true);
        button.setText(R.string.link_add);
        button.setOnClickListener(view -> manager.requestPinAppWidget(
                new ComponentName(this, BudgetWidget.class), null, null));
    }
}
