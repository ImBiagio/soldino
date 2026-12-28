# 0029 — Budget mensili e spese al volo

Data: 2026-12-28 · Stato: accettata

## Contesto

Serve un limite di spesa al mese per categoria, che dica quanto resta. Deve
funzionare per chi segna le spese ogni giorno e per chi registra tutto a fine
mese: per il secondo un contatore fatto solo di movimenti resta fermo per
settimane.

## Decisione

- `Budget`: categoria di spesa, limite al mese, da uno a quattro importi rapidi.
  Vale per tutto il tracker oppure per una persona, e allora conta solo la sua
  quota.
- `QuickSpend`, la **spesa al volo**: abbassa il contatore e basta. Non e' un
  `Transaction`: non tocca saldi, debiti, statistiche ne' riconciliazione.
- Quando arriva il movimento vero **prende il posto** della spesa al volo, cosi'
  non si conta due volte. Si abbinano se il movimento e' registrato dopo il
  tocco, ha una data fra un giorno prima e quattro dopo, e l'importo differisce
  al massimo del 25% (o di 3 euro).
- L'abbinamento si ricalcola a ogni lettura e non si salva: modificare o
  eliminare il movimento rimette da solo le cose a posto.
- Avvisi all'80% e al 100%, una volta sola per mese e per soglia
  (`BudgetAlert`). Nei primi sette giorni si guarda anche il mese prima, per chi
  registra in ritardo.
- Le righe ancora in "Da rivedere" si mostrano a parte e non scalano.

## Conseguenze

- E' una stima: due spese simili negli stessi giorni, di cui una sola
  registrata, possono abbinarsi alla spesa al volo sbagliata. Il totale torna
  esatto quando tutti i movimenti sono registrati.
- Una spesa al volo mai registrata resta nel contatore del suo mese. Si annulla
  dalla pagina Budget.
- Il limite non passa da un mese all'altro: quello che avanza non si somma.
