# 0032 — L'attesa in banca entra nel reale

Data: 2026-12-29 · Stato: accettata · Modifica la 0026

## Contesto

Con la 0026 i pagamenti che la banca ha ancora in attesa (`bank_pending`)
stavano accanto allo scarto senza cambiarlo. Dopo ogni lettura di Hype lo
scarto era quindi diverso da zero per 1-3 giorni, finche' la banca non
contabilizzava: per capire se i conti tornavano Biagio doveva togliere a mente
l'attesa, o rileggere la banca qualche giorno dopo.

## Decisione

Il reale rimette cio' che il saldo disponibile ha gia' tolto:

    reale = conti + in attesa (BTA) − in attesa in banca

`bank_pending` ha il segno della banca (negativo per i pagamenti), quindi
toglierlo alza il reale di quanto il saldo e' sceso. Lo scarto non vede piu'
i pagamenti in attesa; quando la banca li contabilizza il movimento arriva,
l'attesa torna a zero e lo scarto resta fermo.

Vale solo dove `bank_pending` gia' valeva (0026): conti nei totali, con "Saldo
dalla banca" acceso e un saldo di tipo disponibile.

In Conti il reale ha la riga "+ In attesa in banca"; la cascata della dashboard
la scrive nel dettaglio del reale.

## Conseguenze

- Un pagamento in attesa **segnato a mano** prima che la banca lo contabilizzi
  conta due volte: lo scarto sale del suo importo finche' la banca non lo
  contabilizza. Cambia la conseguenza della 0022 ("un pagamento in attesa non
  segnato si vede come scarto"): ora e' quello segnato a vedersi.
- L'attesa vale quanto l'ultima lettura: fra una lettura e l'altra un
  pagamento contabilizzato nel frattempo resta contato finche' non si rilegge.
- La chiusura mensile (`ReconciliationClosing`) salva reale e scarto col
  calcolo nuovo; le chiusure gia' salvate non cambiano.
