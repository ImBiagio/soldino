package it.inoo.soldino;

import android.content.Context;
import android.content.SharedPreferences;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** Cio' che il telefono ricorda: il token, gli ultimi budget letti e la coda da mandare. */
final class Store {
    private static final Object LOCK = new Object();
    private final SharedPreferences prefs;

    Store(Context context) {
        prefs = context.getApplicationContext().getSharedPreferences("widget", Context.MODE_PRIVATE);
    }

    String token() {
        return prefs.getString("token", null);
    }

    void link(String token) {
        synchronized (LOCK) {
            prefs.edit().clear().putString("token", token).commit();
        }
    }

    /** Il server non riconosce piu' il token: il widget torna da collegare. */
    void unlink(String token) {
        synchronized (LOCK) {
            if (token.equals(token())) prefs.edit().clear().commit();
        }
    }

    Ledger ledger() {
        synchronized (LOCK) {
            return read();
        }
    }

    interface Change {
        void apply(Ledger ledger) throws JSONException;
    }

    /** Legge, cambia e salva senza che un altro tocco si infili in mezzo. */
    Ledger edit(Change change) {
        synchronized (LOCK) {
            Ledger ledger = read();
            try {
                change.apply(ledger);
            } catch (JSONException e) {
                throw new IllegalStateException(e);
            }
            prefs.edit()
                    .putString("budgets", ledger.budgets == null ? null : ledger.budgets.toString())
                    .putString("queue", ledger.queue.toString())
                    .putString("last", ledger.last == null ? null : ledger.last.toString())
                    .commit();
            return ledger;
        }
    }

    private Ledger read() {
        try {
            String budgets = prefs.getString("budgets", null);
            String last = prefs.getString("last", null);
            return new Ledger(
                    budgets == null ? null : new JSONObject(budgets),
                    new JSONArray(prefs.getString("queue", "[]")),
                    last == null ? null : new JSONObject(last));
        } catch (JSONException e) {
            return new Ledger(null, new JSONArray(), null);
        }
    }
}
