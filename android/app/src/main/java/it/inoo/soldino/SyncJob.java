package it.inoo.soldino;

import android.app.job.JobParameters;
import android.app.job.JobService;

/** L'invio quando torna la rete: lo fa partire il sistema, anche ad app chiusa. */
public class SyncJob extends JobService {
    @Override
    public boolean onStartJob(JobParameters params) {
        new Thread(() -> jobFinished(params, !Sync.run(this))).start();
        return true;
    }

    @Override
    public boolean onStopJob(JobParameters params) {
        return true;
    }
}
