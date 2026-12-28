package it.inoo.soldino;

import android.app.job.JobInfo;
import android.app.job.JobScheduler;
import android.content.ComponentName;
import android.content.Context;
import android.os.Build;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.IOException;

/** Svuota la coda nell'ordine dei tocchi, poi rilegge i budget. */
final class Sync {
    private static final Object LOCK = new Object();

    /** Vero se e' andato tutto a posto; falso se va riprovato con la rete. */
    static boolean run(Context context) {
        synchronized (LOCK) {
            Store store = new Store(context);
            String token = store.token();
            if (token == null) return true;
            try {
                for (JSONArray queue = store.ledger().queue; queue.length() > 0;
                        queue = store.ledger().queue) {
                    JSONObject item = queue.getJSONObject(0);
                    Api.Reply reply = Api.send(token, item);
                    if (reply.status == 401) return unlinked(context, store, token);
                    if (!reply.ok() && !reply.refused()) return false;
                    store.edit(ledger -> ledger.delivered(item, reply.ok()));
                }
                Api.Reply reply = Api.budgets(token);
                if (reply.status == 401) return unlinked(context, store, token);
                if (!reply.ok()) return false;
                JSONObject budgets = new JSONObject(reply.body);
                // Un tocco fatto adesso resta in coda e si somma: niente si perde.
                store.edit(ledger -> ledger.budgets = budgets);
                return true;
            } catch (IOException | JSONException e) {
                return false;
            } finally {
                BudgetWidget.renderAll(context);
            }
        }
    }

    private static boolean unlinked(Context context, Store store, String token) {
        store.unlink(token);
        return true;
    }

    /** Appena torna la rete (o subito, se c'e'). */
    static void schedule(Context context) {
        JobScheduler jobs = context.getSystemService(JobScheduler.class);
        JobInfo.Builder job = new JobInfo.Builder(1, new ComponentName(context, SyncJob.class))
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setBackoffCriteria(30_000, JobInfo.BACKOFF_POLICY_EXPONENTIAL);
        if (Build.VERSION.SDK_INT >= 31) job.setExpedited(true);
        // Oltre la quota dei lavori urgenti il sistema rifiuta: allora uno normale.
        if (jobs.schedule(job.build()) == JobScheduler.RESULT_FAILURE
                && Build.VERSION.SDK_INT >= 31) {
            jobs.schedule(job.setExpedited(false).build());
        }
    }

    private Sync() {
    }
}
