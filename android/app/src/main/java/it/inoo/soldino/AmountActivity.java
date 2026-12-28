package it.inoo.soldino;

import android.app.Activity;
import android.app.AlertDialog;
import android.os.Bundle;
import android.text.InputType;
import android.view.WindowManager;
import android.view.inputmethod.EditorInfo;
import android.widget.EditText;
import android.widget.FrameLayout;

import org.json.JSONObject;

import java.math.BigDecimal;
import java.math.RoundingMode;

/** "Altro": un importo a mano, sopra la schermata del telefono. */
public class AmountActivity extends Activity {
    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        String budget = getIntent().getStringExtra("budget");
        JSONObject row = new Store(this).ledger().find(budget);
        if (row == null) {
            finish();
            return;
        }
        EditText field = new EditText(this);
        // Testo con tastiera numerica: il tipo "decimal" rifiuta la virgola su molti telefoni.
        field.setInputType(InputType.TYPE_CLASS_NUMBER | InputType.TYPE_NUMBER_FLAG_DECIMAL);
        field.setKeyListener(android.text.method.DigitsKeyListener.getInstance("0123456789.,"));
        field.setImeOptions(EditorInfo.IME_ACTION_DONE);
        field.setSingleLine();
        FrameLayout frame = new FrameLayout(this);
        int side = Math.round(24 * getResources().getDisplayMetrics().density);
        frame.setPadding(side, 0, side, 0);
        frame.addView(field);

        AlertDialog dialog = new AlertDialog.Builder(this)
                .setTitle(row.optString("name"))
                .setMessage(R.string.other_amount)
                .setView(frame)
                .setNegativeButton(R.string.cancel, null)
                .setPositiveButton(R.string.save, (d, which) -> save(budget, field))
                .setOnDismissListener(d -> finish())
                .create();
        field.setOnEditorActionListener((view, action, event) -> {
            save(budget, field);
            dialog.dismiss();
            return true;
        });
        dialog.getWindow().setSoftInputMode(
                WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_VISIBLE);
        dialog.show();
        field.requestFocus();
    }

    private void save(String budget, EditText field) {
        BigDecimal amount = parse(field.getText().toString());
        if (amount == null) return;
        ActionReceiver.add(getApplicationContext(), budget, amount.toPlainString());
        Sync.schedule(getApplicationContext());
    }

    static BigDecimal parse(String text) {
        try {
            BigDecimal amount = new BigDecimal(text.trim().replace(',', '.'))
                    .setScale(2, RoundingMode.HALF_UP);
            return amount.signum() > 0 && amount.precision() <= 12 ? amount : null;
        } catch (NumberFormatException e) {
            return null;
        }
    }
}
