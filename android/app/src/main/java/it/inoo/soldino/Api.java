package it.inoo.soldino;

import android.os.Build;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

/** Le quattro chiamate del widget (ADR 0030). */
final class Api {
    static final class Reply {
        final int status;
        final String body;

        Reply(int status, String body) {
            this.status = status;
            this.body = body;
        }

        boolean ok() {
            return status >= 200 && status < 300;
        }

        /** Riprovare non cambia niente: la richiesta e' sbagliata o non piu' valida. */
        boolean refused() {
            return status == 400 || status == 403 || status == 404;
        }
    }

    static Reply link(String code) throws IOException, JSONException {
        String name = (Build.MANUFACTURER + " " + Build.MODEL).trim();
        JSONObject body = new JSONObject().put("code", code)
                .put("name", name.substring(0, Math.min(80, name.length())));
        return call("POST", "link", null, body);
    }

    static Reply budgets(String token) throws IOException {
        return call("GET", "budgets", token, null);
    }

    static Reply send(String token, JSONObject item) throws IOException, JSONException {
        if ("del".equals(item.getString("op"))) {
            return call("DELETE", "spends/" + item.getString("id"), token, null);
        }
        JSONObject body = new JSONObject().put("id", item.getString("id"))
                .put("budget", item.getString("budget")).put("amount", item.getString("amount"))
                .put("spent_at", item.getString("spent_at"));
        return call("POST", "spends", token, body);
    }

    private static Reply call(String method, String path, String token, JSONObject body)
            throws IOException {
        URL url = new URL(BuildConfig.BASE_URL + "/api/widget/" + path);
        HttpURLConnection http = (HttpURLConnection) url.openConnection();
        try {
            http.setConnectTimeout(4000);
            http.setReadTimeout(6000);
            http.setInstanceFollowRedirects(false);
            http.setRequestMethod(method);
            http.setRequestProperty("Accept", "application/json");
            if (token != null) http.setRequestProperty("Authorization", "Widget " + token);
            if (body != null) {
                http.setDoOutput(true);
                http.setRequestProperty("Content-Type", "application/json");
                try (OutputStream out = http.getOutputStream()) {
                    out.write(body.toString().getBytes(StandardCharsets.UTF_8));
                }
            }
            int status = http.getResponseCode();
            InputStream in = status < 400 ? http.getInputStream() : http.getErrorStream();
            return new Reply(status, in == null ? "" : read(in));
        } finally {
            http.disconnect();
        }
    }

    private static String read(InputStream in) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] buffer = new byte[8192];
        for (int n; (n = in.read(buffer)) > 0; ) out.write(buffer, 0, n);
        return new String(out.toByteArray(), StandardCharsets.UTF_8);
    }

    private Api() {
    }
}
