# 0030 — Gli investimenti sono conti, gli spostamenti si segnano a mano

Data: 2026-12-28 · Stato: accettata

## Contesto

Un piano di accumulo (per esempio un ETF sull'MSCI World) non e' una spesa: i
soldi cambiano conto. Ma il suo valore si muove col mercato, e la riconciliazione
(ADR 0007) leggerebbe ogni oscillazione come uno scarto. L'open banking non
aiuta: la PSD2 copre i conti di pagamento, quindi da un broker arriva la
liquidita' e non il valore dei titoli.

## Decisione

- Un investimento e' un `Account` di tipo `investment`, generico: niente
  strumenti, quote, prezzi o piani automatici. Il valore si aggiorna a mano.
- Oltre al valore tiene il **versato** (`contributed`): quanto ci si e' messo, al
  netto di quanto ripreso. Il guadagno e' valore meno versato.
- La riconciliazione conta il **versato**; il mercato (`investment_gain`) si
  mostra a parte e resta fuori dallo scarto.
- I soldi che cambiano conto si segnano con `AccountTransfer`, fra due conti
  della **stessa persona**: aggiorna i due saldi e il versato. Non e' un
  movimento: budget e statistiche non cambiano. Annullarlo rimette i saldi.
- Se il saldo di un conto lo scrive la banca, lo spostamento non lo tocca: ci
  arriva da solo. La banca non sovrascrive mai un investimento.
- Quando la banca legge l'uscita gia' segnata a mano, la riga in bozza lo dice e
  non si registra da sola.

## Conseguenze

- Integra l'ADR 0025, che lasciava aperta la strada a un tipo dedicato: i
  giroconti trovati nelle bozze continuano a togliersi in coppia.
- Il valore e' vecchio quanto l'ultimo aggiornamento a mano. Prezzi automatici
  si potranno aggiungere senza cambiare il modello.
- Il versato puo' diventare negativo, se si riprende piu' di quanto messo.
