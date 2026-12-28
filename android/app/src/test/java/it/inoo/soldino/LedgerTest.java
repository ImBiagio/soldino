package it.inoo.soldino;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import org.json.JSONArray;
import org.json.JSONObject;
import org.junit.Test;

import java.math.BigDecimal;

public class LedgerTest {
    private static final String MONTH = "2026-12";

    private static Ledger ledger(String spent) throws Exception {
        return new Ledger(new JSONObject("{\"month\":\"2026-12\",\"budgets\":[{\"id\":\"b\","
                + "\"name\":\"Spesa\",\"spent\":\"" + spent + "\"}]}"), new JSONArray(), null);
    }

    private static void spent(String expected, Ledger ledger, String month) {
        BigDecimal actual = ledger.spent(ledger.find("b"), month);
        assertEquals(expected, 0, new BigDecimal(expected).compareTo(actual));
    }

    @Test
    public void ilToccoSiVedeSubitoEAnnullarloLoToglie() throws Exception {
        Ledger ledger = ledger("50.00");
        ledger.add("1", "b", "10", "t", MONTH, 0);
        spent("60", ledger, MONTH);
        assertTrue(ledger.canUndo(1));
        ledger.undo();
        spent("50", ledger, MONTH);
        assertFalse(ledger.canUndo(1));
        assertEquals(2, ledger.queue.length());
    }

    @Test
    public void dopoLInvioIlContatoreNonTornaIndietro() throws Exception {
        Ledger ledger = ledger("50.00");
        ledger.add("1", "b", "10", "t", MONTH, 0);
        ledger.add("2", "b", "5", "t", MONTH, 0);
        ledger.delivered(ledger.queue.getJSONObject(0), true);
        assertEquals(1, ledger.queue.length());
        spent("65", ledger, MONTH);
    }

    @Test
    public void unaSpesaRifiutataSparisce() throws Exception {
        Ledger ledger = ledger("50.00");
        ledger.add("1", "b", "10", "t", MONTH, 0);
        ledger.delivered(ledger.queue.getJSONObject(0), false);
        spent("50", ledger, MONTH);
    }

    @Test
    public void alCambioDiMeseSiRiparteDaZero() throws Exception {
        Ledger ledger = ledger("50.00");
        ledger.add("1", "b", "10", "t", MONTH, 0);
        ledger.add("2", "b", "7", "t", "2027-01", 0);
        spent("7", ledger, "2027-01");
    }

    @Test
    public void importiScrittiAMano() {
        assertEquals("12.50", AmountActivity.parse("12,5").toPlainString());
        assertNull(AmountActivity.parse("0"));
        assertNull(AmountActivity.parse("1,2,3"));
        assertNull(AmountActivity.parse(""));
    }
}
