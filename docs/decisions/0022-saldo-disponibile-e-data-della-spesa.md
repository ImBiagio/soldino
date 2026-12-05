# 0022 — Saldo disponibile, data della spesa e doppioni identici nella sync

Data: 2026-12-05 · Stato: accettata · Modifica in parte la 0019

## Contesto

Il 5/12/2026 la riconciliazione di Biagio dava 47,90 € in più. La caccia ha
mostrato quattro difetti della sincronizzazione con la banca (ADR 0013):

1. **Doppioni identici.** Hype non manda riferimenti: l'id del movimento è
   un'impronta di data, importo e descrizione. Due addebiti uguali lo stesso
   giorno (due Trenitalia da 7,60, due Google da 5,00) avevano la stessa
   impronta e il secondo veniva scartato come già visto: 12,60 € spariti.
2. **Saldo contabile.** La sync scriveva il saldo contabile (ITBD), che non
   toglie i pagamenti con carta in attesa. Biagio quei pagamenti li segna
   subito (a mano o a voce): conto e movimenti non tornavano (183,01 €), lui
   ha corretto a mano e l'interruttore "Saldo dalla banca" si è spento da solo
   (ADR 0019). Da lì il saldo non si aggiornava più.
3. **Data di contabilizzazione.** I movimenti prendevano `booking_date`: per
   Hype un pagamento con carta è contabilizzato 1-3 giorni dopo, mentre il
   giorno vero arriva in `value_date` (`transaction_date` è vuota). Le spese
   finivano nel giorno sbagliato, a volte nel mese sbagliato.
4. **"Importa movimenti dal" fermo.** Per ritrovarsi all'ultima lettura Biagio
   spostava la data a mano dopo ogni sync.

## Decisione

- **Gemelli numerati** (`number_twins`): il primo movimento con un'impronta
  tiene quella di sempre (i movimenti già letti non tornano), dal secondo si
  aggiunge `:2`, `:3`... Contano solo quanti sono, non l'ordine.
- **Prima il saldo disponibile** (`ITAV`, `CLAV`, `XPCD`, poi i contabili): è
  quello che si vede nell'app della banca e torna coi pagamenti segnati appena
  fatti.
- **L'interruttore "Saldo dalla banca" non si spegne più da solo** quando si
  corregge il saldo a mano: con l'interruttore acceso la lettura dopo riporta
  il saldo della banca. Resta per i conti che la banca non mostra interi
  (l'Illimity di Serena col deposito, ADR 0019), ma si spegne solo a mano.
- **Data della spesa**: `transaction_date`, altrimenti la più vecchia fra
  `value_date` e `booking_date` (una valuta futura, tipo carta di credito, non
  sposta la spesa in avanti). La contabilizzazione resta nella riga come
  `booked`: su quella si confrontano `sync_from` e `synced_until`, perché è
  su quella che filtra la banca. Così un pagamento del 3/12 contabilizzato il
  5/12, dopo una lettura del 5/12, entra lo stesso.
- **"Importa movimenti dal" mostra l'ultima lettura** quando c'è
  (`synced_until` pieno); una data appena scelta e non ancora letta resta
  quella scelta. Il limite vero (`sync_from`) non si sposta da solo: spostarlo
  a ogni lettura avrebbe perso i movimenti che qualche banca contabilizza con
  una data già passata. I movimenti nuovi arrivano comunque dall'ultima lettura
  (finestra da `synced_until` meno 5 giorni, i già visti non tornano).

## Conseguenze

- Il saldo dei conti collegati segue la banca a ogni lettura, pagamenti in
  attesa compresi. Un pagamento in attesa non segnato si vede come scarto
  nella riconciliazione finché non lo si segna: è il segnale giusto.
- Quando un pagamento segnato a mano viene contabilizzato arriva dalla banca
  in bozza: si toglie in revisione (i possibili doppioni sono già segnalati).
- I movimenti già importati tengono la data di contabilizzazione: la nuova
  regola vale da ora in poi.
- Correzione dei dati di prod del 5/12/2026: aggiunti i due addebiti persi
  (Google 5,00 e Trenitalia 7,60, con gli id `:2` già segnati come visti) e
  alzato di 60,50 il saldo iniziale di Biagio (Erny's 16,00 + Farmacia 44,50,
  tolti dal saldo Hype del 5/11 ancora in attesa e importati di nuovo il 5/12).
