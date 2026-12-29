# 0033 — Una bozza della banca scartata non torna

Data: 2026-12-29 · Stato: accettata · Modifica la 0013

## Contesto

Con la 0013 "Scarta" su una bozza della banca voleva dire "non adesso": i
movimenti tornavano fra i non visti e `synced_until` si azzerava, cosi' la
lettura dopo ripartiva da "Importa movimenti dal". Nell'uso vero la bozza si
scarta quando non c'e' niente da registrare (per esempio solo uno spostamento
fra conti): la data tornava indietro alla lettura di prima e gli stessi
movimenti si ripresentavano.

## Decisione

Scartare una bozza della banca la cancella e basta: i suoi movimenti restano
visti (`SeenBankTransaction`) e `synced_until` non si tocca. La lettura dopo
riparte dall'ultima, come sempre. Tolta `release_draft`.

## Conseguenze

- Scartare la bozza e togliere le righe una per una ora fanno la stessa cosa:
  quei movimenti non tornano piu'. La conferma lo dice.
- Per riavere movimenti scartati per sbaglio si sposta indietro "Importa
  movimenti dal": la data riparte, ma quelli gia' visti restano esclusi. Vanno
  segnati a mano.
