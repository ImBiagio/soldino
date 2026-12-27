# 0025 — Giroconti fra i propri conti

Data: 2026-12-27 · Stato: accettata

## Contesto

Chi ha piu' conti sposta soldi dall'uno all'altro (una ricarica da Credit
Agricole a Hype, un bonifico verso il conto estero). L'open banking legge i due
conti separatamente: arrivano un'uscita in una bozza e un'entrata nell'altra.
Non sono ne' una spesa ne' un'entrata, e la riconciliazione e' per persona, non
per conto: l'unica cosa corretta e' non registrarle. Farlo a mano voleva dire
togliere le due righe in due bozze diverse; dimenticarne una meta' lasciava uno
scarto pari all'importo (dicembre 2026: oltre 3.000 euro di giroconti tolti a
mano in un mese).

## Decisione

- Le due righe si riconoscono in coppia: bozze della banca in revisione, due
  conti diversi **della stessa persona**, tipo opposto, stesso importo, al
  massimo 4 giorni di distanza. Una riga sta in una coppia sola; fra piu'
  candidate vince la piu' vicina nel tempo.
- La coppia e' salvata su `StatementLine.transfer_pair` e si ricalcola quando
  si apre o si salva la bozza, come i doppioni.
- E' una proposta, come i doppioni: chip "Giroconto con <conto>?" sulla riga e
  un bottone "Togli i giroconti" che elimina le due righe di ogni coppia, anche
  quella nell'altra bozza (`POST statements/<id>/own-transfers`). Una bozza
  rimasta vuota si chiude.
- Il giroconto **non diventa un movimento**: non c'e' un tipo "trasferimento"
  fra conti. Le righe restano "gia' viste" e non tornano alla lettura dopo.

## Conseguenze

- Si riconosce solo se tutti e due i conti sono collegati alla banca e le due
  righe sono ancora in bozza: un prelievo di contanti, o un conto non
  collegato (Illimity), resta da togliere a mano.
- Due importi uguali per caso (un'uscita di 50 su un conto e un'entrata di 50
  su un altro negli stessi giorni) vengono proposti come giroconto: per questo
  resta una proposta e la riga si puo' togliere dalla coppia cambiandola.
- Non resta traccia del giroconto nei movimenti. Se servira' (saldo per conto,
  storico dei trasferimenti) si aggiungera' un tipo dedicato.
