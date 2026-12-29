# 0034 — Cosa si vede degli altri: banche, conti o niente

Data: 2026-12-29 · Stato: accettata · Modifica la 0013

## Contesto

Con la 0013 ognuno vedeva solo le proprie banche collegate, mentre i conti di
tutti stavano in Conti. In casa Biagio vuole poter guardare e rileggere anche
le banche di Serena; in un altro tracker puo' volere l'opposto, che ognuno
veda solo il suo.

## Decisione

`Tracker.others_visibility`, deciso dal proprietario in Setup ("Banche e conti
degli altri"), tre valori:

- **`all`** (Banche e conti): in Banca compaiono anche le banche collegate
  dagli altri, in fondo, con conto abbinato, ultimo saldo, ultima lettura,
  errori e bozza da rivedere. Si possono **rileggere** ("Sincronizza ora"),
  non cambiare: abbinamento, interruttori, data e "Scollega" restano di chi le
  ha collegate.
- **`accounts`** (Solo i conti, default): com'era. Conti di tutti in Conti,
  in Banca solo le proprie.
- **`none`** (Niente): in Conti ognuno vede solo i propri.

Le banche sono chiuse dal server: `bank-connections` e `bank-accounts`
(lettura e `sync`) danno quelle altrui solo con `all`, altrimenti 404;
modifica e cancellazione sempre solo le proprie. La lettura di un conto altrui
usa l'app Enable Banking di chi l'ha collegato e la bozza resta a nome suo.

## Conseguenze

- **`none` e' una scelta di vista, non un muro**: nasconde le sezioni degli
  altri nella pagina Conti. L'API dei conti li da' ancora (servono al form dei
  movimenti e ai filtri) e la dashboard mostra reale e scarto di ogni persona,
  per scelta.
- Con `all` un membro vede IBAN e saldo in banca degli altri, e una sua
  rilettura consuma il limite giornaliero di accessi PSD2 di quel conto.
- Duplicando un tracker l'impostazione segue l'originale.
