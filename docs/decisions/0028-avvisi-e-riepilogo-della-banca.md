# 0028 — Avvisi sul telefono e per mail, riepilogo della lettura della banca

Data: 2026-12-28 · Stato: accettata

## Contesto

La lettura programmata dei conti (ADR 0013) lavora in silenzio: per sapere se
e' arrivato qualcosa, se una banca non ha risposto o se il consenso sta per
scadere bisogna aprire l'app. Servono avvisi, e servono anche ai budget (ADR
0029).

## Decisione

- Un solo punto manda gli avvisi: `core/notify.py`. Sceglie i canali di ogni
  persona (`User`: notifiche, mail, "solo se c'e' qualcosa di nuovo").
- Sul telefono si usa il **Web Push** standard con chiavi VAPID nostre: niente
  Firebase, niente servizio di terzi da registrare. Vale per la PWA, per il
  browser e per l'app Android, che e' la stessa pagina (ADR 0031). Un service
  worker (`public/sw.js`) fa solo questo: nessuna cache delle pagine.
- Senza chiavi VAPID l'app funziona e manda solo le mail.
- Il riepilogo e' **uno per persona** e non uno per conto: conti letti,
  movimenti registrati e da rivedere, conti non letti, consensi in scadenza. Lo
  manda solo la lettura programmata, non "Sincronizza ora".
- **I saldi stanno solo nella mail**: la notifica si legge sulla schermata
  bloccata.

## Conseguenze

- Le chiavi VAPID non si cambiano alla leggera: con chiavi nuove tutti i
  dispositivi vanno riattivati a mano.
- Su iPhone le notifiche arrivano solo con l'app aggiunta alla schermata Home.
- Un dispositivo che il servizio push dichiara sparito viene tolto da solo.
