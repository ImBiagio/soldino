package it.inoo.soldino;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.math.BigDecimal;

/**
 * I budget come li ha detti il server piu' i tocchi non ancora arrivati: il
 * contatore scende subito, anche senza rete. Niente Android qui: si prova coi test.
 */
final class Ledger {
    /** Per quanto resta il tasto "Annulla" dell'ultimo tocco. */
    static final long UNDO_MILLIS = 60 * 60 * 1000L;

    /** La risposta di /api/widget/budgets: {month, budgets: [...]}. */
    JSONObject budgets;
    /** In ordine: {op: "add", id, budget, amount, spent_at, month} o {op: "del", id, ...}. */
    JSONArray queue;
    /** L'ultimo tocco, per annullarlo: {id, budget, amount, name, at}. */
    JSONObject last;

    Ledger(JSONObject budgets, JSONArray queue, JSONObject last) {
        this.budgets = budgets;
        this.queue = queue;
        this.last = last;
    }

    JSONArray rows() {
        return budgets == null ? new JSONArray() : budgets.optJSONArray("budgets");
    }

    JSONObject find(String budget) {
        JSONArray rows = rows();
        for (int i = 0; i < rows.length(); i++) {
            JSONObject row = rows.optJSONObject(i);
            if (row.optString("id").equals(budget)) return row;
        }
        return null;
    }

    void add(String id, String budget, String amount, String spentAt, String month, long now)
            throws JSONException {
        JSONObject row = find(budget);
        queue.put(new JSONObject().put("op", "add").put("id", id).put("budget", budget)
                .put("amount", amount).put("spent_at", spentAt).put("month", month));
        last = new JSONObject().put("id", id).put("budget", budget).put("amount", amount)
                .put("month", month).put("name", row == null ? "" : row.optString("name"))
                .put("at", now);
    }

    boolean canUndo(long now) {
        return last != null && now - last.optLong("at") < UNDO_MILLIS;
    }

    /** L'annullamento va in coda dopo la spesa: vale anche se quella sta gia' partendo. */
    void undo() throws JSONException {
        if (last == null) return;
        queue.put(new JSONObject().put("op", "del").put("id", last.getString("id"))
                .put("budget", last.getString("budget")).put("amount", last.getString("amount"))
                .put("month", last.getString("month")));
        last = null;
    }

    /** Speso nel mese ``month``: quello del server piu' la coda di quel mese. */
    BigDecimal spent(JSONObject row, String month) {
        // Al cambio di mese, finche' non si rilegge, si riparte da zero.
        BigDecimal total = month.equals(budgets.optString("month"))
                ? new BigDecimal(row.optString("spent", "0")) : BigDecimal.ZERO;
        for (int i = 0; i < queue.length(); i++) {
            JSONObject item = queue.optJSONObject(i);
            if (!item.optString("budget").equals(row.optString("id"))
                    || !item.optString("month").equals(month)) continue;
            BigDecimal amount = new BigDecimal(item.optString("amount"));
            total = "add".equals(item.optString("op")) ? total.add(amount) : total.subtract(amount);
        }
        return total.signum() < 0 ? BigDecimal.ZERO : total;
    }

    /**
     * Il primo della coda e' arrivato: esce, e il suo effetto passa nei numeri
     * salvati, cosi' il contatore non torna indietro finche' non si rileggono.
     */
    void delivered(JSONObject item, boolean accepted) throws JSONException {
        JSONArray rest = new JSONArray();
        boolean removed = false;
        for (int i = 0; i < queue.length(); i++) {
            JSONObject each = queue.getJSONObject(i);
            if (!removed && each.optString("op").equals(item.optString("op"))
                    && each.optString("id").equals(item.optString("id"))) {
                removed = true;
            } else {
                rest.put(each);
            }
        }
        queue = rest;
        JSONObject row = find(item.optString("budget"));
        if (!removed || !accepted || row == null
                || !item.optString("month").equals(budgets.optString("month"))) return;
        BigDecimal amount = new BigDecimal(item.optString("amount"));
        BigDecimal spent = new BigDecimal(row.optString("spent", "0"));
        spent = "add".equals(item.optString("op")) ? spent.add(amount) : spent.subtract(amount);
        row.put("spent", spent.max(BigDecimal.ZERO).toPlainString());
    }
}
