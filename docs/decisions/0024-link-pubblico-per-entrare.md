# 0024 — Link pubblico per entrare in un tracker

Data: 2026-12-17 · Stato: accettata

## Contesto

Gli inviti sono per email: il proprietario scrive un indirizzo, parte la mail,
e il link si accetta solo con quell'indirizzo (ADR 0012). Per un gruppo (una
vacanza, una cena fra amici) è scomodo: bisogna sapere le email di tutti e
invitarli uno a uno. Serve un link solo da girare nella chat del gruppo, che
faccia entrare chiunque lo apra, anche chi non ha ancora un account.

## Decisione

- Un link per tracker, **spento di default**: `Tracker.join_code` (128 bit
  casuali, `secrets.token_urlsafe(16)`, unico) e `Tracker.join_role`
  (`editor` o `viewer`, mai `owner`). Migrazione `trackers.0012`.
- Lo gestisce solo il proprietario, da `trackers/{id}/join-link`: GET lo
  legge, POST lo crea o lo **rigenera** (il vecchio smette di valere), PATCH
  cambia solo il ruolo, DELETE lo spegne.
- Il link è `/entra/<codice>`. Anteprima pubblica (`GET join/<codice>`: nome
  del tracker, proprietario, quante persone ci sono, ruolo) e ingresso col
  login (`POST join/<codice>/accept`). Chi non ha un account lo crea su
  cornhub (ADR 0021) e poi torna sulla pagina; il login riporta su `/entra/…`.
- Chi entra diventa membro **attivo** col ruolo del link e peso 50. Se aveva
  già un invito per email in sospeso vale quello (ruolo e peso compresi). Chi
  era già dentro torna nel tracker senza doppioni.
- **Chi è stato tolto non rientra** dal link (403): serve un invito nuovo per
  email. Un tracker archiviato non accetta nessuno.
- Anteprima e ingresso hanno il rate limit di login e inviti (`auth`).

## Conseguenze

Chiunque abbia il link entra, quindi vale quanto la chat in cui gira: per
questo nasce spento, si rigenera con un clic e chi viene tolto non rientra.
Il codice non scade da solo: un gruppo usa lo stesso link per tutta la
vacanza. Gli inviti per email restano, per chi vuole il controllo sull'indirizzo.

Scartati: un token firmato stateless come per gli inviti (non si può revocare
senza cambiare la chiave di tutti) e una richiesta di ingresso da approvare
(un passaggio in più per il caso tipico, che è un gruppo di amici).

Trovato insieme: `invite` e `join-link` sono rotte scritte a mano in
`trackers/urls.py`, non da un router, quindi il `permission_classes` di
`@action` non si applicava e un editor poteva mandare inviti. Ora il controllo
del proprietario sta dentro le view (`_require_owner`).
