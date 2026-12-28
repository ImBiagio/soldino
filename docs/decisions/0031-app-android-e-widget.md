# 0031 — App Android col widget dei budget

Data: 2026-12-28 · Stato: accettata

## Contesto

Una PWA non puo' mettere un widget sulla schermata del telefono: serve un'app
Android. Riscrivere Soldino in nativo per un widget non ha senso.

## Decisione

- `android/` e' un'app piccola in Java: apre il sito a schermo intero (Trusted
  Web Activity) e aggiunge il widget. Ogni novita' del sito arriva senza
  aggiornare l'app.
- Il widget mostra i budget piu' vicini al limite, con i tasti rapidi, "Altro" e
  l'annullamento dell'ultimo tocco. Ogni tocco e' una spesa al volo (ADR 0029).
- **Funziona senza rete**: i tocchi stanno in una coda sul telefono, il contatore
  scende subito e il sistema li manda appena puo'. L'identificativo nasce sul
  telefono, quindi un invio ripetuto non conta due volte.
- **Accesso separato dalla sessione**: il telefono si collega con un codice
  creato dall'Account (dieci minuti, una volta sola) e riceve un token che apre
  solo `/api/widget/*`. Sul server ne resta l'hash. Si revoca dall'Account.
- Si distribuisce come APK firmato da noi, servito dal sito
  (`/app/soldino.apk`), non dal Play Store. `/.well-known/assetlinks.json` lega
  l'app al dominio: senza, il sito si apre con la barra del browser.

## Conseguenze

- La chiave di firma e' insostituibile: persa quella, chi ha l'app deve
  disinstallarla. Sta fuori dal repo, con una copia nel vault.
- Per una versione nuova: alzare `versionCode`, ricompilare, copiare l'APK in
  `frontend/public/app/`. L'app non si aggiorna da sola.
- Google sta introducendo la verifica degli sviluppatori anche per le app fuori
  dal Play Store: quando arrivera' in Italia l'installazione potra' chiedere
  passaggi in piu'.
- Niente widget su iPhone.
