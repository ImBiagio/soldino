package it.inoo.soldino;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

import java.time.Instant;
import java.time.YearMonth;
import java.util.UUID;

/** I tasti del widget. Il numero cambia subito, l'invio parte dopo. */
public class ActionReceiver extends BroadcastReceiver {
    static final String ADD = "it.inoo.soldino.ADD";
    static final String UNDO = "it.inoo.soldino.UNDO";
    static final String REFRESH = "it.inoo.soldino.REFRESH";

    @Override
    public void onReceive(Context context, Intent intent) {
        String action = String.valueOf(intent.getAction());
        if (ADD.equals(action)) {
            add(context, intent.getStringExtra("budget"), intent.getStringExtra("amount"));
        } else if (UNDO.equals(action)) {
            new Store(context).edit(Ledger::undo);
            BudgetWidget.renderAll(context);
        }
        // L'invio non sta qui: i tocchi arrivano uno alla volta, e con la rete lenta
        // il secondo aspetterebbe il primo.
        Sync.schedule(context);
    }

    static void add(Context context, String budget, String amount) {
        // L'id nasce qui: lo stesso tocco mandato due volte conta una volta sola.
        String id = UUID.randomUUID().toString();
        new Store(context).edit(ledger -> ledger.add(id, budget, amount,
                Instant.now().toString(), YearMonth.now().toString(), System.currentTimeMillis()));
        BudgetWidget.renderAll(context);
    }
}
