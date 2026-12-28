package it.inoo.soldino;

import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProvider;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.View;
import android.widget.RemoteViews;

import org.json.JSONArray;
import org.json.JSONObject;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.text.NumberFormat;
import java.time.YearMonth;
import java.util.Currency;
import java.util.HashSet;
import java.util.Set;

/** Il widget: una riga per budget, coi tasti rapidi. */
public class BudgetWidget extends AppWidgetProvider {
    private static final int HEADER_DP = 52;
    private static final int ROW_DP = 78;

    @Override
    public void onUpdate(Context context, AppWidgetManager manager, int[] ids) {
        renderAll(context);
        Sync.schedule(context);
    }

    @Override
    public void onAppWidgetOptionsChanged(Context context, AppWidgetManager manager, int id,
            Bundle options) {
        manager.updateAppWidget(id, render(context, options));
    }

    static void renderAll(Context context) {
        AppWidgetManager manager = AppWidgetManager.getInstance(context);
        for (int id : manager.getAppWidgetIds(new ComponentName(context, BudgetWidget.class))) {
            manager.updateAppWidget(id, render(context, manager.getAppWidgetOptions(id)));
        }
    }

    private static RemoteViews render(Context context, Bundle options) {
        RemoteViews root = new RemoteViews(context.getPackageName(), R.layout.widget);
        Store store = new Store(context);
        Ledger ledger = store.ledger();
        JSONArray rows = ledger.rows();
        root.setOnClickPendingIntent(R.id.refresh, action(context, ActionReceiver.REFRESH, "", ""));
        root.setTextViewText(R.id.title, context.getString(R.string.title));

        if (store.token() == null || rows.length() == 0) {
            boolean linked = store.token() != null;
            root.setTextViewText(R.id.message, context.getString(!linked ? R.string.link_prompt
                    : ledger.budgets == null ? R.string.loading : R.string.empty));
            root.setViewVisibility(R.id.message, View.VISIBLE);
            root.setViewVisibility(R.id.rows, View.GONE);
            root.setViewVisibility(R.id.refresh, linked ? View.VISIBLE : View.GONE);
            root.setOnClickPendingIntent(R.id.message, linked ? open(context, "")
                    : PendingIntent.getActivity(context, 0, new Intent(context, LinkActivity.class),
                            PendingIntent.FLAG_IMMUTABLE));
            return root;
        }

        root.setViewVisibility(R.id.message, View.GONE);
        root.setViewVisibility(R.id.rows, View.VISIBLE);
        root.setViewVisibility(R.id.refresh, View.VISIBLE);
        root.setOnClickPendingIntent(R.id.title, open(context, ""));
        root.removeAllViews(R.id.rows);

        int height = options.getInt(AppWidgetManager.OPTION_APPWIDGET_MAX_HEIGHT, 0);
        int fits = height == 0 ? 3 : Math.max(1, (height - HEADER_DP) / ROW_DP);
        int shown = Math.min(fits, rows.length());
        boolean manyTrackers = trackers(rows) > 1;
        for (int i = 0; i < shown; i++) {
            root.addView(R.id.rows, row(context, ledger, rows.optJSONObject(i), manyTrackers));
        }

        header(context, root, ledger, rows.length() - shown);
        return root;
    }

    /** In alto: l'ultimo tocco da annullare, oppure quanti budget non ci stanno. */
    private static void header(Context context, RemoteViews root, Ledger ledger, int hidden) {
        boolean undo = ledger.canUndo(System.currentTimeMillis());
        // Nella lingua dell'app: i testi del layout li legge la schermata del telefono.
        root.setTextViewText(R.id.undo, context.getString(R.string.undo));
        root.setViewVisibility(R.id.undo, undo ? View.VISIBLE : View.GONE);
        StringBuilder title = new StringBuilder(context.getString(R.string.title));
        if (undo) {
            JSONObject budget = ledger.find(ledger.last.optString("budget"));
            title.setLength(0);
            title.append(context.getString(R.string.last, money(
                    new BigDecimal(ledger.last.optString("amount")),
                    budget == null ? "EUR" : budget.optString("currency")),
                    ledger.last.optString("name")));
            root.setOnClickPendingIntent(R.id.undo, action(context, ActionReceiver.UNDO, "", ""));
        } else if (hidden > 0) {
            title.append(" · ").append(context.getString(R.string.more, hidden));
        }
        if (ledger.queue.length() > 0) {
            title.append(" · ").append(context.getString(R.string.waiting));
        }
        root.setTextViewText(R.id.title, title);
    }

    private static RemoteViews row(Context context, Ledger ledger, JSONObject budget,
            boolean manyTrackers) {
        RemoteViews row = new RemoteViews(context.getPackageName(), R.layout.widget_row);
        String id = budget.optString("id");
        String currency = budget.optString("currency", "EUR");
        BigDecimal limit = new BigDecimal(budget.optString("limit"));
        BigDecimal spent = ledger.spent(budget, YearMonth.now().toString());
        BigDecimal left = limit.subtract(spent);
        int percent = spent.multiply(BigDecimal.valueOf(100))
                .divide(limit, 0, RoundingMode.DOWN).min(BigDecimal.valueOf(1000)).intValue();

        String name = budget.optString("name");
        if (budget.optBoolean("personal")) name = context.getString(R.string.personal, name);
        row.setTextViewText(R.id.name,
                manyTrackers ? name + " · " + budget.optString("tracker_name") : name);
        row.setTextViewText(R.id.left, context.getString(
                left.signum() < 0 ? R.string.over : R.string.left, money(left.abs(), currency)));
        int color = percent >= 100 ? R.color.error
                : percent >= 80 ? R.color.warning : R.color.primary;
        // Come risorsa segue da solo il tema chiaro o scuro; prima di Android 12 il
        // colore resta quello dell'ultimo aggiornamento.
        if (Build.VERSION.SDK_INT >= 31) row.setColor(R.id.left, "setTextColor", color);
        else row.setTextColor(R.id.left, context.getColor(color));
        // Tre barre, una per colore: da un widget non si cambia il colore di una sola.
        bar(row, R.id.bar_primary, percent < 80, percent);
        bar(row, R.id.bar_warning, percent >= 80 && percent < 100, percent);
        bar(row, R.id.bar_error, percent >= 100, percent);
        row.setOnClickPendingIntent(R.id.open,
                open(context, "/t/" + budget.optString("tracker") + "/budget"));

        row.removeAllViews(R.id.buttons);
        if (!budget.optBoolean("can_spend")) {
            row.setViewVisibility(R.id.buttons, View.GONE);
            return row;
        }
        JSONArray quick = budget.optJSONArray("quick_amounts");
        for (int i = 0; quick != null && i < quick.length(); i++) {
            String amount = String.valueOf(quick.optInt(i));
            row.addView(R.id.buttons, chip(context, "+" + amount,
                    action(context, ActionReceiver.ADD, id, amount)));
        }
        Intent other = new Intent(context, AmountActivity.class)
                .setData(Uri.parse("soldino://amount/" + id)).putExtra("budget", id);
        row.addView(R.id.buttons, chip(context, context.getString(R.string.other),
                PendingIntent.getActivity(context, 0, other, PendingIntent.FLAG_IMMUTABLE
                        | PendingIntent.FLAG_UPDATE_CURRENT)));
        return row;
    }

    private static void bar(RemoteViews row, int view, boolean visible, int percent) {
        row.setViewVisibility(view, visible ? View.VISIBLE : View.GONE);
        if (visible) row.setProgressBar(view, 100, Math.min(100, percent), false);
    }

    private static RemoteViews chip(Context context, String label, PendingIntent click) {
        RemoteViews chip = new RemoteViews(context.getPackageName(), R.layout.widget_chip);
        chip.setTextViewText(R.id.chip, label);
        chip.setOnClickPendingIntent(R.id.chip, click);
        return chip;
    }

    /** Il ``data`` diverso tiene separati i tasti: gli extra da soli non bastano. */
    private static PendingIntent action(Context context, String action, String budget,
            String amount) {
        Intent intent = new Intent(context, ActionReceiver.class).setAction(action)
                .setData(Uri.parse("soldino://action/" + budget + "/" + amount))
                .putExtra("budget", budget).putExtra("amount", amount)
                .addFlags(Intent.FLAG_RECEIVER_FOREGROUND);
        return PendingIntent.getBroadcast(context, 0, intent,
                PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
    }

    private static PendingIntent open(Context context, String path) {
        Intent intent = new Intent(context,
                com.google.androidbrowserhelper.trusted.LauncherActivity.class)
                .setAction(Intent.ACTION_VIEW).setData(Uri.parse(BuildConfig.BASE_URL + path));
        return PendingIntent.getActivity(context, 0, intent, PendingIntent.FLAG_IMMUTABLE);
    }

    private static int trackers(JSONArray rows) {
        Set<String> found = new HashSet<>();
        for (int i = 0; i < rows.length(); i++) found.add(rows.optJSONObject(i).optString("tracker"));
        return found.size();
    }

    static String money(BigDecimal value, String currency) {
        NumberFormat format = NumberFormat.getCurrencyInstance();
        try {
            format.setCurrency(Currency.getInstance(currency));
        } catch (IllegalArgumentException e) {
            return value.toPlainString() + " " + currency;
        }
        boolean whole = value.stripTrailingZeros().scale() <= 0;
        format.setMinimumFractionDigits(whole ? 0 : 2);
        format.setMaximumFractionDigits(whole ? 0 : 2);
        return format.format(value);
    }
}
