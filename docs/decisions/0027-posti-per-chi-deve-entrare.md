# 0027 — Posti per chi deve ancora entrare

Data: 2026-12-28 · Stato: accettata · Modificata dalla 0035

## Contesto

Le divisioni contavano solo i membri già entrati. In un gruppo appena creato chi
segna la prima spesa è da solo: la quota "di default" è 100% sua, e quando gli
altri entrano le spese vecchie vanno ridivise a mano una per una. Serve dire
subito quante persone sono, e avere le divisioni giuste da quel momento.

## Decisione

- Si imposta **quante persone siete** (`people`, da 1 a 50) alla creazione del
  tracker e dal Setup (solo proprietario, `PATCH trackers/<id>`).
- Per ogni persona che manca c'è un **posto**: una `Membership` attiva con
  `is_placeholder` (migrazione `trackers.0013`) e un **utente segnaposto** suo
  (`posto-<uuid>@posti.invalid`, spento, senza password). Quote, saldi, debiti,
  "ha pagato" lo trattano come un membro qualsiasi, senza casi speciali.
  L'email inventata non esce dall'API e i segnaposto non vanno su cornhub.
- Un posto si può chiamare col nome della persona (`place_name`).
- **Chi entra** (link o invito) prende un posto: se ce n'è più d'uno sceglie il
  suo ("Chi sei?"), altrimenti il primo. Tutto ciò che puntava al segnaposto
  (quote, pagamenti, pareggi, ricorrenze, bozze, storico) passa a lui e il
  segnaposto si elimina. Il peso è quello del posto, il ruolo quello del link o
  dell'invito. Finiti i posti si entra lo stesso, e si è uno in più.
- **Una persona in meno**: la sua parte delle spese già scritte passa agli altri
  in proporzione alle loro quote. Non si può se ha movimenti a suo nome o se una
  spesa è tutta sua.
- **Una persona in più** vale per le spese nuove: quelle già scritte non
  cambiano, perché non si sa se c'era anche lei.
- I nomi dei posti li vede solo chi ha fatto login; senza, solo quanti sono.

## Conseguenze

- `TransactionSplit.user` resta obbligatorio e nessun calcolo è cambiato.
- Il passaggio di mano segue tutte le chiavi verso `User` da `_meta`: un modello
  nuovo con una chiave verso l'utente è già coperto. **Un id utente dentro un
  JSON no**: oggi c'è solo `RecurringRule.split_template`, gestito a parte in
  `trackers/places.py`.
- Scelto il posto sbagliato non si torna indietro da soli.
- Duplicando un tracker i posti si rifanno nuovi: un segnaposto sta in un
  tracker solo.

## Alternative scartate

- **Solo un numero sul tracker**, dividendo per N: la parte di chi manca non
  sarebbe di nessuno, e somma delle quote e saldi non tornerebbero.
- **Ridividere tutto quando entra qualcuno**: cambierebbe spese vecchie a cui
  magari non ha partecipato.
- **Quote con `user` vuoto**: un caso speciale in ogni query di saldi e report.
