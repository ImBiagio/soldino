# 0023 — Sottrarre o aggiungere un movimento a un altro

Data: 2026-12-05 · Stato: accettata

## Contesto

Caso reale, novembre 2026: Biagio paga il Burger King 48,50 con la carta,
Giacomo gli ridà 19,90 per la sua parte. La spesa vera di Biagio è 28,60.
Fino a oggi lo si sistemava a mano: si abbassava la spesa a 28,60 e si
cancellava l'entrata di Giacomo, perdendo traccia del perché. Lo stesso al
contrario: Esselunga pagata 110,02 con la carta e 19,90 col saldo PayPal è una
spesa sola da 129,92.

Giacomo non è membro del tracker, quindi non è un caso da "chi deve cosa":
è un rimborso che riduce una spesa.

## Decisione

- Azione `POST /trackers/{id}/transactions/{pk}/absorb` con `{source}`: il
  movimento `pk` assorbe `source`. **Stesso tipo si somma** (due pezzi della
  stessa spesa), **tipo opposto si sottrae** (un rimborso da una spesa).
- Le quote si **riproporzionano sugli importi** salvati, come quando si cambia
  l'importo senza toccare la divisione: una cena 50/50 resta 50/50.
- `source` va nel **cestino** (soft delete, audit con la history) e nella nota
  di chi assorbe resta una riga `− 19.90 Giacomo (16/11/26)`. Se `source`
  veniva dalla banca, il movimento resta "già visto" e non torna alla sync.
- Vincoli: stesso tracker, **stesso pagatore** (la riconciliazione è per cassa
  e per persona: un rimborso incassato da Serena non riduce una spesa pagata da
  Biagio), risultato **sopra zero**.
- Nel form di modifica il bottone "Sottrai o aggiungi un movimento" apre la
  lista dei movimenti dello stesso pagatore, con la ricerca e l'anteprima del
  risultato (48,50 − 19,90 = 28,60).

## Conseguenze

La riconciliazione non cambia: entrata ed uscita si compensavano già. Cambiano
le statistiche per categoria, che ora mostrano la spesa vera. Scartati: un
campo "rimborsato" sulla spesa (un movimento in più da tenere allineato) e un
legame permanente fra i due movimenti (complica modifiche e cancellazioni per
un caso che si chiude una volta).
