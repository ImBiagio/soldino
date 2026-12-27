# 0026 — Lo scarto spiegato: in attesa in banca e chiusura mensile

Data: 2026-12-27 · Stato: accettata

## Contesto

La riconciliazione (ADR 0007) dice quanto i conti si discostano dai movimenti,
non perche'. Il 27/12/2026 due scarti (-67,49 e -12,53) hanno richiesto di
rileggere a mano banche e storico per scoprire che:

- una parte non era un errore: pagamenti con carta ancora in attesa. Dal
  saldo disponibile (ADR 0022) sono gia' usciti, ma il movimento arriva solo
  quando la banca lo contabilizza;
- gli errori veri erano tutti dell'ultimo mese, ma senza un punto fermo si e'
  dovuto ripartire dal saldo iniziale di ottobre.

## Decisione

- **In attesa in banca.** A ogni lettura si salvano sul conto collegato somma
  (col segno) e numero dei movimenti `PDNG` (`BankAccount.pending_amount`,
  `pending_count`) e se il saldo letto e' di un tipo che li comprende
  (`balance_available`: ITAV, CLAV, XPCD). La riconciliazione espone
  `bank_pending`: la somma sui conti della persona che sono nei totali, hanno
  "Saldo dalla banca" acceso e un saldo disponibile. **Non cambia lo scarto**:
  lo affianca.
- **Chiusura mensile.** Il primo del mese (00:10) `close_month` salva per ogni
  membro attivo con almeno un conto atteso, reale e scarto del mese appena
  chiuso (`accounts.ReconciliationClosing`, una per persona e mese, mai
  riscritta). La riconciliazione espone per persona `last_closing`.

## Conseguenze

- `bank_pending` vale quanto l'ultima lettura: fra una lettura e l'altra puo'
  essere vecchio. Chi segna a mano il pagamento appena fatto vede comunque la
  cifra in attesa: e' un'informazione, non una correzione.
- La chiusura fotografa i conti come sono a mezzanotte del primo: con conti a
  mano non aggiornati o una lettura vecchia, lo scarto salvato li contiene.
- La chiusura non blocca nulla: un movimento con data nel mese chiuso si puo'
  ancora aggiungere, e lo scarto di oggi lo conta.
