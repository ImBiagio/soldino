# Soldino

Expense tracker collaborativo: due o più persone su un tracker condiviso, ognuno
registra le sue spese, l'app calcola chi deve cosa a chi. Nasce per sostituire
`Expense_Tracker_2026.xlsx`.

Django + DRF + Postgres + Celery/Redis + React (Vite), tutto in Docker Compose.

---

## Avvio

```bash
cp .env.example .env && docker compose up --build
```

| | |
|---|---|
| App | http://localhost:5173 |
| API | http://localhost:8000/api |
| Docs OpenAPI | http://localhost:8000/api/docs/ |
| Admin Django | http://localhost:8000/admin/ |

Per entrare serve **cornhub** in locale (repo cornhub: `docker compose up`, su
http://localhost:8095, backend sulla 8096) con l'app registrata
([ADR 0021](docs/decisions/0021-account-e-ai-tramite-cornhub.md)):

```bash
docker compose -f ../cornhub/compose.yaml exec backend python manage.py register_app soldino --name Soldino --url http://localhost:5173 --extra-redirect http://localhost:8000/api/auth/sso/callback
```

`CORNHUB_CLIENT_ID`, `CORNHUB_CLIENT_SECRET` e `CORNHUB_APP_TOKEN` stampati
vanno nel `.env` (con `API_PUBLIC_URL=http://localhost:8000`); l'account si
crea su http://localhost:8095/registrati. Senza `CORNHUB_APP_TOKEN` l'AI è
spenta. Le mail dell'app (inviti) finiscono nella console del worker:
`docker compose logs -f worker`.

Il codice è montato come volume: hot reload attivo su backend e frontend.

> **Dopo aver generato nuove migrazioni, ricostruisci l'immagine:**
> `docker compose build backend`. In sviluppo il bind mount le rende comunque
> visibili, ma l'immagine no — e in produzione non c'è mount, quindi `migrate`
> allo startup fallirebbe con `Dependency on app with no migrations`. Sintomo
> lato browser: **"Failed to fetch"**, cioè l'API non risponde affatto.

### ⚠️ Avvia sempre con entrambi i file compose

`docker-compose.override.yml` è quello che monta il codice come volume. La CLI lo
carica da sola, ma **solo se non passi `-f`**: `docker compose -f docker-compose.yml up`
lo salta e i container girano sul codice congelato dentro l'immagine — niente
hot reload, e modifiche che sembrano non avere effetto.

Vale anche per gli IDE: la run configuration Docker Compose di PyCharm punta a
un file solo. Va aggiunto anche `docker-compose.override.yml` (Run → Edit
Configurations → Compose → Compose files).

Se qualcosa non si aggiorna, la diagnosi è una sola riga — se non stampa nulla,
il mount non c'è:

```bash
docker inspect soldino-frontend-1 --format '{{range .Mounts}}{{.Source}} -> {{.Destination}}{{"\n"}}{{end}}'
```

e si rimedia con:

```bash
docker compose up -d --force-recreate
```

### Due stack sulla stessa macchina

Un secondo stack (un worktree con `COMPOSE_PROJECT_NAME` suo, app su `:5174`,
API su `:8001`) deve avere anche un **`REFRESH_COOKIE_NAME` diverso**, es.
`soldino_refresh_kind`, nell'`environment` del backend. I cookie non
distinguono le porte: con lo stesso nome il login su uno stack sovrascrive il
cookie dell'altro, e al reload successivo quello finisce su `/accedi` con due
`401 Utente non valido` sul refresh. Meglio anche una `DJANGO_SECRET_KEY`
diversa, così i token di uno stack non valgono sull'altro.

---

## Come si usa

**Budget.** Dal menu "Budget" si sceglie una categoria e quanto spenderci al
mese. I tasti +5, +10, +20 segnano una spesa al volo: il contatore scende, ma
non nasce nessun movimento. Quando registri quello vero, prende il suo posto.

![La pagina Budget](docs/media/budget.jpg)

**Widget Android.** In Account, "App Android e widget": scarica l'app, tocca
"Collega un telefono", scrivi il codice nell'app e aggiungi il widget "Budget".

<img src="docs/media/widget-android.png" alt="Il widget dei budget" width="360">

**Investimenti.** In Conti crea un conto di tipo "Investimento" con il valore di
oggi e quanto ci hai versato. Quando sposti soldi davvero, segnalo con "Sposta
soldi".

**Lettura della banca ogni giorno.** La frequenza si sceglie nel Setup del
tracker; notifica e mail del riepilogo in Account, "Avvisi".

## I servizi, e perché ci sono

| Servizio | Cosa fa |
|---|---|
| `db` | Postgres 16. `pg_trgm` e `unaccent` abilitate da migration |
| `redis` | Coda dei task Celery (db 1) e cache Django (db 0) |
| `backend` | Django + DRF |
| `worker` | Esegue i task Celery |
| `beat` | Scheduler: accoda i task ricorrenti a orario |
| `frontend` | Vite in dev, build statica servita da nginx in prod |

**Perché Redis.** Fa due lavori, nessuno dei due sostituibile da Postgres senza
fatica: è la **coda** da cui il `worker` prende i task (lo scan con l'AI, il
job notturno delle ricorrenze) ed è la **cache** dove DRF tiene i contatori del
rate limit (login, upload dello scan), che devono essere
condivisi fra i processi gunicorn e veloci. Non fa da result backend: il valore
di ritorno dei task non lo legge nessuno, lo stato dello scan sta nel DB
(`CELERY_TASK_IGNORE_RESULT`).

**Redis, worker e beat sono tre pezzi della stessa cosa:** far girare codice
fuori dal ciclo richiesta/risposta. Django scrive in coda su Redis "esegui il
task X" e risponde subito; il `worker` lo prende ed esegue per conto suo; `beat`
è la sveglia che accoda i task a orario (non li esegue: accoda soltanto, per
questo servono due processi distinti).

**Lo Scan dell'estratto conto** gira nel `worker` (`scan_statement`): la lettura
con l'AI (tramite cornhub) richiede 10–30 secondi e non può stare dentro una richiesta.

**Il beat ha quattro job**: `materialize_due_rules` alle 3:00, che
scrive le occorrenze scadute delle ricorrenze con `auto_commit` (le altre
restano proposte finché qualcuno non le approva o le salta dalla UI);
`flush_expired_tokens` alle 4:00, che pulisce la blacklist dei refresh token;
`sync_all_bank_accounts` alle 6:15, che legge i conti in banca secondo la
frequenza del tracker (mai, se nel Setup è "Mai"); `translate_categories` ogni
ora al minuto 20, che traduce i nomi delle categorie rimasti senza traduzione
(ADR 0020). Sono qui da subito perché
il piano li vuole in compose dall'inizio (§1.2) e perché la fase 3 li rende
indispensabili: lo Scan di un estratto conto (estrazione testo → OCR → chiamata
LLM) è decine di secondi e non può stare dentro una view.

---

## Autenticazione

**Account unico della suite su cornhub** ([ADR 0021](docs/decisions/0021-account-e-ai-tramite-cornhub.md)):
in Soldino non ci sono registrazione, password, conferma email né reset. Il
login passa da cornhub.it (OpenID Connect con PKCE, `backend/apps/users/sso.py`
e il client `backend/apps/core/cornhub.py`, identico in tutte le app):

1. senza sessione il frontend va su `/accedi?next=<percorso>`, che rimanda
   (al massimo una volta ogni 30 secondi, per non girare in tondo) a
   `GET /api/auth/sso/start?next=...`;
2. cornhub fa entrare (o registrare) e torna su `GET /api/auth/sso/callback`;
   il backend verifica l'id_token (RS256, `iss`, `aud`, `nonce`), trova
   l'utente per `cornhub_sub` o, la prima volta, per **email verificata** (così
   gli account di prima restano con i loro dati), altrimenti lo crea senza
   password; nome, email e lingua si aggiornano a ogni login;
3. da lì la sessione è quella di Soldino, sotto.

Custom `User` con **email come username**. Ibrido JWT:

- **access token** (15 min) in memoria JS, inviato in `Authorization: Bearer`
- **refresh token** (14 giorni) in cookie `httpOnly`, `SameSite=Lax`,
  `path=/api/auth`, ruotato a ogni refresh

La credenziale che dura a lungo sta dove il JavaScript non arriva (un XSS non la
può esfiltrare), quella che gira su ogni richiesta sta dove il CSRF non arriva
(header esplicito, nessun automatismo del browser). Mai `localStorage`.

Il costo accettato è che un access token **non è revocabile** prima della
scadenza — da cui i 15 minuti. Il refresh invece sì: il **logout** mette in
blacklist quello del cookie e risponde con il `logout_url` di cornhub, che
chiede se uscire anche dall'account della suite. A ogni refresh si chiede a
cornhub se l'account è ancora attivo e abilitato a Soldino (cache 2 minuti; se
cornhub non risponde si lascia passare): se no, tutte le sessioni dell'utente
finiscono in blacklist. Il refresh si legge solo dal
cookie, mai dal body. La rotazione non blacklista il token vecchio: due schede
che rinnovano insieme si butterebbero fuori a vicenda. Il frontend tiene comunque
**un solo refresh in volo** (`frontend/src/lib/api.ts`): il doppio effetto di
StrictMode all'avvio e le query che prendono 401 insieme aspettano la stessa
risposta.

**Inviti ai tracker** (ADR 0012 per le mail): restano di Soldino. La mail
porta a `/inviti/<token>`, un'anteprima pubblica; chi non è dentro entra con
cornhub e torna lì, chi non ha un account lo crea su cornhub
(`register_url` da `GET /api/auth/config`, in un'altra scheda: la
registrazione di cornhub non riporta indietro) e poi torna ad accedere. Dopo
l'invito il proprietario vede anche il **link di invito** da copiare o
condividere (WhatsApp, messaggi), e lo riapre dal bottone link accanto a ogni
invito in sospeso (`GET trackers/<id>/members/<id>/invite-link`, solo owner):
il link vale 30 giorni e si accetta solo con l'email invitata.

**Link per entrare** ([ADR 0024](docs/decisions/0024-link-pubblico-per-entrare.md)):
in alternativa all'invito per email il proprietario accende da Setup un link
unico del tracker (`/entra/<codice>`) da girare a tutti, per esempio nella chat
di un gruppo. Chi lo apre entra con cornhub (o si registra lì) col ruolo
scelto per il link; il link si rigenera o si spegne quando si vuole, e chi è
stato tolto non rientra da lì.

**Quante persone siete** ([ADR 0027](docs/decisions/0027-posti-per-chi-deve-entrare.md)):
alla creazione o dal Setup il proprietario dice in quanti sono, e le spese si
dividono subito per tutti. Chi manca ha un *posto* (una membership attiva con un
utente segnaposto, `trackers/places.py`), che si può chiamare col suo nome; chi
entra dal link di gruppo dice chi è ("Chi sei?": un posto, oppure "Sono un nuovo
membro") e col posto si ritrova quote e debiti già scritti. Chi ha la mail già
fra i membri (invitato o già dentro) entra direttamente come se stesso, senza
domande (ADR 0035).
Togliere un posto ridivide la sua parte fra gli altri; aggiungerne uno vale per
le spese nuove.

Le mail partono dal `worker` Celery dopo il commit (l'SMTP può essere lento o giù:
riprova con attesa crescente), in testo e HTML con un solo layout
(`backend/templates/emails/`). In produzione SMTP di Brevo, lo stesso account
di cinemino.

**Account** (`/account`, dalla lista tracker o dal menu): nome ed email in sola
lettura, con i link all'account della suite e alle chiavi AI su cornhub
(`GET /api/auth/config`); qui restano lingua e ordine del menu.

**Utenti di prima di cornhub**: `manage.py export_cornhub_users > utenti.json`
li esporta (con l'hash della password, mai la password) per l'import su
cornhub; al primo login si agganciano per email.

Login e inviti hanno un **rate limit** (10/min per IP, `THROTTLE_AUTH`), il
refresh 60/min, l'upload dello scan 20/ora (`THROTTLE_SCAN`, ogni upload è una
chiamata all'AI).

Ruoli: solo il proprietario modifica il tracker (nome, valuta, impostazioni),
lo archivia o lo elimina; non si può invitare né promuovere un secondo
proprietario. In produzione `prod.py` rifiuta di partire con la
`DJANGO_SECRET_KEY` di default, Swagger è visibile solo allo staff loggato
nell'admin e Postgres non espone porte (la `5433` sta solo nell'override di
sviluppo). Gli inviti usano token firmati
stateless (`django.core.signing`), senza tabelle da mantenere.

> **Nota:** cinemino usa session + CSRF, non JWT. La divergenza è deliberata,
> vedi [ADR 0004](docs/decisions/0004-auth-jwt-cookie.md).

> **In sviluppo** `CORS_ALLOW_ALL_ORIGINS` è attivo insieme a
> `CORS_ALLOW_CREDENTIALS`: qualsiasi origine può leggere le risposte dell'API.
> In produzione vale la lista esplicita da `DJANGO_CSRF_TRUSTED_ORIGINS`.

---

## Interfaccia

Material 3 Expressive, palette tonale generata dal seed `#1b6c2f`. I token
stanno come custom properties in `src/index.css` e Tailwind li mappa sui nomi di
ruolo M3 (`bg-surface-container`, `text-on-primary`), così nel markup non
compaiono hex. Roboto Flex per il testo, **Roboto Mono per ogni importo**,
Material Symbols Rounded per le icone.

Navigation rail su desktop, bottom bar con FAB sotto i 768px. La palette è solo
chiara: il design non definisce una variante scura. **Ordine e visibilità delle
voci** li sceglie ogni utente ("Gestisci il menu" nel menu o in Account): si
salvano in `User.nav_order` e `User.nav_hidden`, e le prime quattro visibili
finiscono nella bottom bar. Una voce nascosta esce solo dal menu: la pagina
resta raggiungibile dal suo indirizzo e dai link dell'app.

**Lingue: italiano e inglese** (ADR 0016), con il gettext di Django anche nel
frontend. L'italiano è la lingua sorgente; l'inglese sta in
`backend/locale/en/LC_MESSAGES/` (`django.po` per il backend, `djangojs.po`
per il frontend). Nel frontend si usano `gettext`, `ngettext`, `interpolate`
di `src/lib/i18n.ts`, solo con stringhe letterali; il catalogo arriva da
`/api/i18n/catalog` prima di montare l'app. Il selettore sta sotto il login,
nel menu e in Account; la scelta va nel cookie `django_language` e su
`User.language`, che decide anche la lingua delle mail.

I colori e le icone delle categorie sono **dati** (`Category.color`,
`Category.icon`), non scelte del client: la UI li legge dall'API. Anche il
**nome** arriva già nella lingua di chi legge: `Category.name_translations`,
riempito per le categorie di default da un dizionario e per le altre dall'AI
(cornhub, a nome di chi scrive il nome o del proprietario del tracker) nel worker, appena create o rinominate e ogni ora per quelle rimaste indietro
([ADR 0020](docs/decisions/0020-nomi-delle-categorie-tradotti.md)). Dal Setup
una traduzione si corregge a mano, lingua per lingua, senza toccare il nome
originale (quello del foglio).

**Ogni menu a tendina è lo stesso `Picker`** (`components/Picker.tsx`): si
apre in un portal sopra la pagina (dentro la riga dei filtri, che scorre in
orizzontale, un menu `absolute` veniva tagliato e i filtri sembravano non
funzionare), con la ricerca sempre attiva sulle categorie e oltre le 7 voci per
il resto, frecce/Invio/Esc da tastiera. `components/selects.tsx` lo veste da
campo di un form (`SelectField`, con un input nascosto per `FormData`) o da
chip di filtro (`ChipSelect`). I conti si mostrano come "Conto - Persona"
(`accountLabel`).

> I font arrivano da Google Fonts via `<link>`. In produzione conviene
> self-hostarli e servire un subset del font delle icone.

## I principi che reggono il modello

Sono le decisioni che costano care se prese dopo. Ognuna vive in un punto preciso:

| Principio | Dove |
|---|---|
| Una sola tabella per spese ed entrate, `amount` sempre positivo | `Transaction.type` + `CheckConstraint` |
| `Decimal(12,2)` ovunque, mai `float` | `apps/core/money.py` |
| `DateField` per la data del movimento | `Transaction.date` — nel foglio gli orari fantasma spostavano le spese di mese |
| "Coppia" non è un utente | `TransactionSplit`, uno per persona |
| I saldi si calcolano, non si memorizzano | `services/debts.py` |
| Ogni scrittura da fonte esterna passa da approvazione | `RecurringRule.auto_commit` |
| Soft delete + audit | `apps/core/models.BaseModel` + `django-simple-history` |
| Isolamento per tracker con un mixin, non a mano | `apps/core/scoping.py` |

### La ripartizione a centesimi

Il pezzo più delicato. `allocate()` divide in centesimi interi e assegna il resto
col metodo del resto maggiore, tie-break deterministico sull'indice: la somma
delle quote è **esattamente** il totale, sempre. Arrotondare ogni riga
separatamente perde o crea centesimi, e un centesimo perso rompe l'invariante.

Lo stesso algoritmo è replicato in `frontend/src/lib/money.ts` (in `BigInt`,
così anche l'ordine dei resti coincide col `Decimal`) perché l'anteprima del
widget di split non deve mai divergere dal risultato salvato — 100,01 € al
50/50 mostra 50,01 / 50,00 e salva 50,01 / 50,00.

L'API accetta **pesi** (70/70 è lecito, fra 0 e 100) ma `share_pct` salva la
percentuale effettiva; la verità contabile resta `share_amount`. Le percentuali
a due decimali non bastano a ricostruire gli importi (333,33 su 1000 è 33,33%,
che riapplicato dà 333,30): per questo se cambia l'importo il backend
riproporziona sugli importi salvati, e il form riapre a importi esatti un
movimento che le percentuali non riproducono.

### Chi deve cosa: semplificato o per coppia

`Tracker.simplify_debts` (Setup, solo proprietario, acceso di default) decide
come si propongono i bonifici. Acceso: dal saldo netto di ciascuno, col minor
numero di bonifici anche fra persone senza spese in comune (Anna paga per
Bruno, Bruno per Carla → Carla dà i soldi ad Anna). Spento: ognuno restituisce
a chi ha pagato per lui, al netto di cosa gli deve l'altro e dei pareggi fra i
due. In due persone coincidono; in ogni caso ognuno arriva allo stesso saldo
netto. Vedi [ADR 0009](docs/decisions/0009-semplifica-debiti.md).

### Due tipi di tracker, una sola contabilità

`Tracker.kind` sceglie l'interfaccia, non i conti
([ADR 0010](docs/decisions/0010-tipo-di-tracker-come-preset.md)):

- `household` (default): tracking continuo di casa o coppia, tutto come prima.
- `group`: dividere le spese alla Splitwise (viaggi, cene fra amici). Il
  frontend nasconde Conti, In attesa, Ricorrenze, lo scan dal "+" e la
  riconciliazione; il form propone solo spese, senza conto, con lo split
  "di default" fra tutti; la dashboard apre su "Tutti" con chi deve cosa in
  primo piano e il totale speso (con chi ha pagato e la quota di ciascuno) al
  posto del mese.

Modello dati, split, debiti, summary e riconciliazione non guardano il tipo:
cambiarlo dal Setup (solo proprietario) non tocca nessun dato e le sezioni
nascoste ricompaiono intatte. Le regole "si vede o no" stanno tutte in
`frontend/src/lib/trackerKind.ts`.

### La riconciliazione

```
atteso = saldo iniziale + entrate incassate − spese pagate ± pareggi
reale  = conti + in attesa (BTA, anche negativo)
delta  = reale − atteso
```

Per persona e per **cassa**: contano le spese che uno ha pagato e le entrate che
ha incassato, non le quote (una cena da 100 divisa a metà toglie 100 dal conto
di chi paga; l'altra metà è un credito che rientra col pareggio). Il saldo
iniziale e la data da cui contare stanno sul membro. Il totale del tracker è la
somma delle persone. Vedi [ADR 0007](docs/decisions/0007-riconciliazione-per-persona.md).

Cosa vede ognuno degli altri lo decide il proprietario in Setup
(`Tracker.others_visibility`, [ADR 0034](docs/decisions/0034-cosa-si-vede-degli-altri.md)):
banche e conti (le banche degli altri si vedono e si rileggono, non si
cambiano), solo i conti (default) o niente (in Conti solo i propri).

Due aiuti intorno allo scarto
([ADR 0026](docs/decisions/0026-scarto-spiegato.md)): `bank_pending`, i
pagamenti che la banca ha ancora **in attesa** (il saldo disponibile li ha già
tolti, il movimento arriva dopo: il reale li rimette, così non fanno scarto,
[ADR 0032](docs/decisions/0032-attesa-in-banca-nel-reale.md)), e `last_closing`, lo scarto salvato il primo
di ogni mese per il mese appena chiuso (`apps.accounts.tasks.close_month`):
quello che è cambiato è nato dopo quella data.

È la funzione più preziosa del foglio, quindi ha un endpoint suo e sta in cima
alla dashboard (globale e per persona) e nella tab Conti.

---

## Struttura

Le funzioni generiche che servivano in più punti stanno in un `methods.py`
per app: `core/methods.py` (email normalizzate, token firmati, mail di
servizio, somme di importi, validatori), `trackers/methods.py` (chi è membro
attivo di un tracker), `transactions/methods.py` (`create_transaction`, l'unico
modo di scrivere un movimento con i suoi split, usato da form, BTA e
ricorrenze). La logica di dominio resta nei `services/`. Nel frontend lo stesso
ruolo lo fanno `lib/money.ts` (`normalizeDecimal`, `formatCents`), gli helper
`useSaveResource` / `useDeleteResource` di `api/hooks.ts`, `lib/hooks.ts`
(click fuori, Esc), `lib/labels.ts` (etichette degli enum), `lib/colors.ts`
(palette di membri e categorie), `components/Picker.tsx` e `components/selects.tsx`
(ogni menu a tendina) e le primitive di
`components/ui.tsx` (`IconButton`, `StatusPill`, `MemberChips`).

```
backend/
├── config/settings/     base · dev · prod · test
└── apps/
    ├── core/            BaseModel, money.py, methods.py, scoping, permessi, normalize
    ├── users/           User custom + auth JWT
    ├── trackers/        Tracker, Membership, Category, inviti
    ├── accounts/        Account, PendingItem (il foglio BTA)
    ├── transactions/    Transaction, TransactionSplit, Settlement
    │   └── services/    debts · splits · reports
    ├── recurring/       RecurringRule + task Celery
    ├── budgets/         Budget, spese al volo, avvisi, API del widget
    └── ingestion/       import e scan (fasi 2-3, vuoto)
frontend/src/
├── api/                 hook TanStack Query
├── lib/                 client HTTP, auth, money, format, hook, etichette, colori, tipi
├── components/          UI, select condivise, SplitWidget
└── features/            per dominio: auth, trackers, transactions, dashboard…
android/                 app Android (TWA) e widget dei budget
docs/decisions/          ADR
```

---

## Comandi

Test del backend:

```bash
docker compose run --rm --no-deps -e DJANGO_SETTINGS_MODULE=config.settings.test backend pytest
```

Lint del backend:

```bash
docker compose run --rm --no-deps backend ruff check apps config
```

Typecheck del frontend:

```bash
docker compose run --rm --no-deps frontend npx tsc -b
```

Superuser per l'admin:

```bash
docker compose run --rm --no-deps backend python manage.py createsuperuser
```

Traduzioni: dopo aver aggiunto o cambiato testi, estrarre le stringhe di
backend e frontend, tradurre in `backend/locale/en/LC_MESSAGES/*.po` e
ricompilare. I `.mo` si committano insieme ai `.po`.

```bash
docker compose run --rm --no-deps backend python manage.py makemessages -l en -i staticfiles --no-obsolete
```

Il frontend prima si traspila in JS (`npm run i18n:js` → `frontend/.i18n/`,
ignorata da git): xgettext non regge il JSX annidato e perderebbe stringhe
senza avvisare. Poi `makemessages` gira sul JS:

```bash
docker compose exec frontend npm run i18n:js
```

```bash
docker compose run --rm --no-deps -v "$PWD/frontend/.i18n:/i18n:ro" -w /i18n backend python /app/manage.py makemessages -d djangojs -l en -e js --no-location --no-obsolete
```

```bash
docker compose run --rm --no-deps backend python manage.py compilemessages -l en
```

Rigenerare il client tipizzato dallo schema OpenAPI:

```bash
docker compose run --rm --no-deps frontend npm run api:generate
```

---

**Notifiche push**: una coppia di chiavi VAPID per ambiente (la pubblica va al
browser, la privata firma gli invii), in `VAPID_PUBLIC_KEY` e
`VAPID_PRIVATE_KEY` del `.env` e nel vault. Senza, solo mail. Cambiarle vuol dire
riattivare le notifiche su ogni dispositivo. Per generarle:

```bash
docker compose run --rm --no-deps backend python -c "from py_vapid import Vapid01; from py_vapid.utils import b64urlencode; from cryptography.hazmat.primitives import serialization as s; v=Vapid01(); v.generate_keys(); print('VAPID_PUBLIC_KEY=' + b64urlencode(v.public_key.public_bytes(s.Encoding.X962, s.PublicFormat.UncompressedPoint))); print('VAPID_PRIVATE_KEY=' + b64urlencode(v.private_key.private_numbers().private_value.to_bytes(32, 'big')))"
```

**App Android**: serve un JDK 17 (`JAVA_HOME`) e l'SDK Android (`ANDROID_HOME`).
La firma sta in `android/keystore/` (`soldino.jks` e `keystore.properties`),
fuori da git: la copia è nel vault. Per una versione nuova alzare `versionCode`
in `android/app/build.gradle.kts`, poi:

```bash
cd android && ./gradlew testDebugUnitTest assembleRelease && cp app/build/outputs/apk/release/app-release.apk ../frontend/public/app/soldino.apk
```

Per provarla nell'emulatore contro lo stack locale:

```bash
cd android && ./gradlew assembleDebug -Psoldino.url=http://localhost:8000 && adb reverse tcp:8000 tcp:8000 && adb install -r app/build/outputs/apk/debug/app-debug.apk
```

## Deploy (produzione)

**https://sold.inoo.it**, sul homeserver accanto a cinemino (`cinem.inoo.it`).
Stesso schema di cinemino: push sul branch **`prod`** → la GitHub Action
(`.github/workflows/prod.yml`) fa ruff, pytest, tsc ed eslint e pubblica
`soldino-backend:prod` e `soldino-web:prod` su ghcr.io → sul server
**Watchtower** (quello di cinemino, ogni 5 minuti) vede il tag nuovo e ricrea i
container. Le migrazioni girano all'avvio del backend.

```bash
git push origin main:prod    # deploy: fa tutto la Action + Watchtower
```

Sul server:

```
              ┌─ edge (Caddy, ~/edge) ── unico con le porte 80/443, certificati
internet ─────┤     cinem.inoo.it ──► cinemino-web:80
              │     sold.inoo.it  ──► soldino-web:80   (rete Docker "edge")
              │
~/soldino ────┴─ web (Caddy: SPA + /api /admin /static → backend)
                 backend (gunicorn) · worker · beat · redis · db (Postgres 16)
```

- `deploy/compose.prod.yaml` e un `.env` (modello `deploy/.env.prod.example`)
  stanno in `~/soldino`; nessuna porta pubblicata.
- Il proxy condiviso `edge` e la copia offsite dei backup stanno nel repo
  [homeserver](https://github.com/ImBiagio/homeserver) (`edge/`, `offsite/`) e
  si aggiornano con il suo `./deploy.sh`. Un dominio nuovo è un blocco nel
  Caddyfile di quel repo.
- I Caddy delle app si fidano delle `X-Forwarded-*` dell'edge
  (`trusted_proxies private_ranges`): Django vede l'HTTPS e l'admin, che si
  apre solo dalla LAN di casa, guarda il `client_ip` vero e non l'IP dell'edge.
- `GET /api/health` serve all'healthcheck del container (esente dal redirect HTTPS).

**Segnalazione errori.** Con `SENTRY_DSN` nel `.env` del server le eccezioni
non gestite di backend, worker e beat arrivano a GlitchTip (compatibile Sentry,
`sentry-sdk` con le integrazioni Django e Celery, `config/sentry.py`). Parte in
dev e prod solo se la variabile non è vuota, mai nei test; `SENTRY_ENVIRONMENT`
vale `production` se manca. Il frontend ha `@sentry/react`
(`src/lib/sentry.ts`) con la DSN passata alla build dell'immagine web
(`VITE_SENTRY_DSN`, dalla variabile del repo `SENTRY_DSN_FRONTEND` su
GitHub). Niente dati personali (`send_default_pii=False`), niente tracing.

**cornhub in produzione.** Backend, worker e beat stanno anche sulla rete
Docker esterna `cornhub` (creata dal compose di cornhub) e parlano con
`http://cornhub-backend:8000`; il browser va su https://cornhub.it. Client e
token: `manage.py register_app soldino --name Soldino --url https://sold.inoo.it`
sul server di cornhub, valori nel `.env` e nel vault.

**Backup.** Il servizio `backup` del compose fa un `pg_dump` compresso ogni
notte a mezzanotte e a ogni avvio, in `~/soldino/backups/` (`daily/` 7 giorni,
`weekly/` 4 settimane, `monthly/` 6 mesi, `last/` l'ultimo). Lo stesso servizio
gira per cinemino. Restore, in un database vuoto con lo stesso utente:

```bash
gunzip -c backups/last/soldino-latest.sql.gz | docker compose -f compose.prod.yaml exec -T db psql -U soldino -d <db-vuoto>
```

Primo avvio (già fatto il 2026-10-15):

```bash
docker network create edge                 # una volta, vedi repo homeserver
cd ~/soldino && docker compose -f compose.prod.yaml up -d
cd ~/edge && docker compose up -d          # file dal repo homeserver
docker compose -f ~/soldino/compose.prod.yaml exec backend python manage.py createsuperuser
```

## Invarianti verificate dai test

382 test, `pytest` + `factory-boy` + `hypothesis`. Coverage 100% su
`apps/core/money.py`.

- `Σ split.share_amount == transaction.amount`, sempre — vincolo applicativo in
  `Transaction.validate_splits()`, più property test sulla ripartizione
- `Σ net == 0` su ogni tracker — property test Hypothesis su scenari misti
- Con i debiti semplificati o per coppia, ognuno riceve o dà esattamente il
  proprio `net` (property test a tre persone)
- Il logout revoca il refresh, due refresh in parallelo con lo
  stesso cookie passano entrambi, il nome del cookie separa due stack, il login
  ha un rate limit, conversioni BTA e ricorrenze non puntano a
  persone, categorie o conti di altri tracker (`apps/core/tests/test_security.py`)
- Login con cornhub (finto, id_token firmati nel test): firma, state, nonce,
  redirect solo interni, aggancio per email solo se verificata, account spento
  su cornhub = sessione chiusa (`apps/users/tests/test_sso.py`); client AI e
  errori di cornhub (`apps/core/tests/test_cornhub_ai.py`)
- Nessun endpoint restituisce dati di tracker altrui —
  `apps/trackers/tests/test_isolation.py` copre collezioni annidate, ruoli,
  inviti pendenti, split verso non membri, categorie di altri tracker
- Chi prende un posto libero non sposta un centesimo dei saldi, e togliere un
  posto riporta le quote in pari (`apps/trackers/tests/test_places.py`)
- Cambiare `Tracker.kind` non cambia saldi, summary né riconciliazione, e solo
  il proprietario può farlo (`apps/trackers/tests/test_kind.py`)
- Un `Settlement` azzera i debiti senza comparire nelle statistiche per categoria
- Un possibile duplicato viene **segnalato, non bloccato**: nel foglio esistono
  righe legittimamente identiche
- Modificare un movimento senza toccare gli split non sposta centesimi;
  cambiarne l'importo riproporziona sugli importi, non sulle percentuali
- Una ricorrenza senza `auto_commit` non avanza da sola, e un doppio "Approva"
  non scrive due volte (`apps/recurring/tests/`)

---

## Stato

**Fase 0 — completa.** Compose con tutti e sei i servizi, settings per ambiente,
estensioni Postgres, pre-commit, schema OpenAPI.

**Fase 1 — completa.** Tutti gli endpoint del piano (§2.3) e tutte e sette le
schermate (§2.6): login/registrazione/invito, lista tracker, lista movimenti con
filtri persistiti in URL e modifica inline di importo e categoria, form con
widget di split a quattro modalità, dashboard, impostazioni, BTA.

**Ciclo di vita del tracker** (Setup, solo proprietario): archivia e ripristina
(`POST /trackers/{id}/archive` · `/unarchive`): l'archiviato resta consultabile,
finisce nel gruppo "Archiviati" della lista e non riceve ricorrenze automatiche.
Elimina (`DELETE /trackers/{id}`, conferma scrivendo il nome) è un soft delete
che porta giù anche le membership, perché le rotte annidate controllano quelle.
Duplica (`POST /trackers/{id}/duplicate`, [ADR 0017](docs/decisions/0017-duplicare-un-tracker.md))
crea un tracker nuovo con categorie e impostazioni, a scelta membri, conti e
ricorrenze; mai movimenti, pareggi e voci in attesa.

**Voci in attesa**: quelle aperte si modificano (tocco sulla riga o matita,
`PATCH`); convertite e annullate no (400).

**Conferme**: niente `window.confirm`. `useConfirm()` di
`components/ConfirmDialog.tsx` apre un dialog Material 3 dell'app e risolve a
`true`/`false` (`if (!(await confirm({...}))) return`). Resta nativo solo
l'avviso del browser quando si chiude la scheda con una revisione non salvata
(`beforeunload` non si può disegnare).

**Tipo di tracker** (`kind`: `household` o `group`, scelto alla creazione e
modificabile dal Setup): un tracker `group` mostra solo spese e chi deve cosa.

**Dashboard per persona** (`?vista=<id>`, di default la propria; nei `group` "tutti") e globale
(`?vista=tutti`): chi deve cosa, mese, categorie e riconciliazione seguono la
vista. **Conti** (`/t/:id/conti`): conti raggruppati per persona, saldo
iniziale e confronto atteso/reale di ciascuno.

**Scan estratto conto** (`/t/:id/scan`, [ADR 0008](docs/decisions/0008-scan-estratto-conto.md)).
Si carica il PDF, un task Celery lo fa leggere all'AI tramite cornhub
(funzione **grande** `statement`: la paga la chiave AI dell'utente, e accanto
al bottone `AiCost` dice chi paga e quanto) e le righe finiscono in una bozza da rivedere in
tabella: data, titolo, importo, tipo, categoria, chi paga, divisione; si
eliminano e aggiungono righe. Solo "Registra" le scrive nei movimenti
(`source=scan`). La categoria viene prima dallo storico dell'esercente, poi
dall'AI che legge le **descrizioni** delle categorie. I possibili doppioni sono
segnalati e ricontrollati ogni volta che si apre la bozza; un pagamento PayPal
e il suo addebito in banca ("PAYPAL *...") si riconoscono anche a tre giorni
di distanza. I titoli che arrivano dalla banca sono ripuliti (via "PAGAMENTO
PRESSO", il bonifico ricevuto tiene la causale, un addebito diretto riprende il
titolo dato il mese prima allo stesso mandato) e la descrizione originale resta
nella nota del movimento; `manage.py backfill_bank_lines [--apply]` la aggiunge
ai movimenti gia' importati e corregge le date rimaste alla contabilizzazione.
Un **giroconto** fra due conti della stessa persona (uscita su
un conto, entrata uguale sull'altro entro 4 giorni) e' proposto in coppia e
"Togli i giroconti" elimina le due righe da tutte e due le bozze
([ADR 0025](docs/decisions/0025-giroconti-fra-i-propri-conti.md)). Il PDF si cancella appena letto. Le righe in attesa che arrivano
dalla banca seguono la stessa regola: storico subito, poi il task
`suggest_statement_categories` chiede all'AI la categoria delle righe scoperte
(solo il testo, senza PDF, a nome di chi ha collegato la banca; se l'AI non
risponde restano senza).

**Saldo dalla banca** ([ADR 0019](docs/decisions/0019-saldo-a-mano-sui-conti-collegati.md)).
Ogni lettura della banca aggiorna il saldo del conto abbinato finché
`BankAccount.sync_balance` è acceso. Correggere a mano il saldo di un conto
collegato lo spegne: la banca può dare un saldo parziale (Illimity senza il
deposito) e il giro successivo cancellava l'allineamento. Il saldo letto resta
in `bank_balance`, mostrato nella pagina Banca accanto all'interruttore;
riaccenderlo riporta subito il conto a quel valore.

**AI tramite cornhub** ([ADR 0021](docs/decisions/0021-account-e-ai-tramite-cornhub.md)):
nessuna chiave nell'app. Tutte le letture passano da `_generate()` in
`backend/apps/ingestion/services/ai.py`, che chiama `cornhub.generate` con il
nome della funzione e l'utente: `statement` (grande), `receipt`, `voice`,
`categories`, `translate` (piccole, sulla chiave di casa). Modelli e ripieghi
quando un provider è sovraccarico li sceglie cornhub. Un errore di cornhub
(serve la chiave, limite raggiunto) finisce sull'import con il suo codice e la
revisione mostra il link alle chiavi AI.

**Scan scontrino** (`/t/:id/scontrino`, dal "+" → "Da scontrino",
[ADR 0014](docs/decisions/0014-scan-scontrino.md)). "Scatta una foto" apre la
fotocamera del telefono, "Scegli una foto" la galleria. L'AI legge
esercente, data e totale e propone la categoria; nella revisione la foto sta
sopra l'unica riga e si ingrandisce toccandola. "Registra spesa" scrive il
movimento (`source=receipt`) e cancella la foto. C'è anche nei tracker per
dividere le spese, dove la riga nasce già divisa fra tutti.

**Andamento del patrimonio** (`GET /trackers/{id}/balance-history?date_from&date_to&user_id`):
giorno per giorno il patrimonio (`balance`: saldo iniziale + entrate − **quota**
delle spese) e la cassa (`cash`: come la riconciliazione). Quello anticipato per
gli altri resta un credito, quindi pagare per intero una spesa condivisa non fa
scendere la curva più della propria metà ([ADR 0018](docs/decisions/0018-curva-del-patrimonio.md)).
In Grafici è una curva che si ferma a oggi, con la cassa tratteggiata dove se ne
stacca e il punto "oggi, conti + crediti" per vedere lo scarto; in dashboard la
riconciliazione, sempre per cassa, è un grafico a cascata (saldo iniziale →
entrate → uscite → atteso → scarto → reale).

**Grafici** (`/t/:id/grafici`). Entrate e
uscite degli ultimi 12 mesi, ripartizione per categoria e per persona, filtri
per periodo (mese, trimestre, anno, date libere), persona e categoria, tutti
nell'URL. Con una persona selezionata ogni totale è la sua **quota** dagli split,
non l'importo pieno: `GET /trackers/{id}/summary?user_id=…&date_from=…&date_to=…&category=…`.
Entrate e uscite usano solo `primary` ed `error`, con legenda e tabella: la
coppia verde/rosso regge ai daltonici solo con un secondo indizio.
Un click su una categoria filtra i grafici e apre sotto **i movimenti di quella
categoria con gli stessi filtri** (periodo, persona come `split_user`, con la sua
quota), più "Apri in Movimenti" con gli stessi parametri nell'URL.
`category=none` vale sia nel summary sia in `GET …/transactions` per "Senza
categoria".

**Come stai andando e prospetti** (in Grafici, sotto la curva;
`GET /trackers/{id}/forecast?lookback=6&horizon=6&user_id=…`). La media è sui
mesi **completi** prima di quello in corso (3, 6 o 12, scelti in pagina e
nell'URL come `media` e `prospetto`), senza i mesi prima del primo movimento;
un mese vuoto dopo il primo movimento conta. Quattro numeri: speso questo mese
contro la media rapportata ai giorni passati, risparmio stimato a fine mese
(quello che c'è + la media dei giorni che restano), risparmio medio al mese con
la percentuale sulle entrate, patrimonio fra N mesi. Due grafici: il risparmio
mese per mese (pieno quello successo, tenue quello stimato, linea della media)
e il patrimonio previsto, che parte da quello di oggi (lo stesso della curva) e
avanza di un mese medio alla volta, con la forbice fra il mese peggiore e il
migliore. Sotto, le sei categorie di uscita più pesanti: speso finora, tacca
dove direbbe la media oggi, media di un mese intero. Segue il filtro persona
(quote), non il periodo né la categoria: parte sempre da oggi.

**Fase 2 — parziale.** `RecurringRule` con costo mensilizzato e annualizzato,
task beat giornaliero, vista Ricorrenze con divisione fra i membri. Con
`auto_commit=False` la ricorrenza propone soltanto: `POST …/recurring-rules/{id}/approve`
e `…/skip` gestiscono la proposta in una sola transazione.

**Budget** (`/t/:id/budget`, card in Oggi,
[ADR 0029](docs/decisions/0029-budget-e-spese-al-volo.md)). Limite mensile per
categoria, di tutto il tracker o di una persona (conta la sua quota). Scala con i
movimenti registrati e con le spese al volo, che non sono movimenti. Avvisi
all'80% e al 100%, una volta al mese.

**Investimenti e spostamenti**
([ADR 0030](docs/decisions/0030-investimenti-come-conti.md)). Un investimento è
un conto col valore aggiornato a mano e il versato: la riconciliazione conta il
versato, il mercato resta fuori dallo scarto. "Sposta soldi" registra un
passaggio fra due conti della stessa persona e non tocca le statistiche.

**Avvisi** ([ADR 0028](docs/decisions/0028-avvisi-e-riepilogo-della-banca.md)).
Notifiche Web Push e mail, scelte in Account: riepilogo dopo ogni lettura
programmata della banca, consenso in scadenza, budget. I saldi stanno solo nella
mail.

**App Android e widget**
([ADR 0031](docs/decisions/0031-app-android-e-widget.md)). `android/`: il sito a
schermo intero più il widget dei budget, che funziona anche senza rete.

### Cosa manca

- **Import del foglio (§3.1).** `Expense_Tracker_2026.xlsx` non è nel repo, e il
  criterio di accettazione della fase 2 è "i numeri coincidono col foglio":
  senza i dati veri non è verificabile. `POST /transactions/bulk` è già il punto
  di atterraggio dell'import.
- **Togliere le città dal normalizzatore merchant.** Serve un gazetteer, si fa in
  fase 2 sui dati veri. Vedi [ADR 0005](docs/decisions/0005-normalizzatore-merchant.md).
- **Fasi 3-5.** Scope non toccato, come da piano.
