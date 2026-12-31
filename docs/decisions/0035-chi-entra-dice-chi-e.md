# 0035 — Chi entra dice chi è: mai un posto preso di nascosto

Data: 2026-12-31 · Stato: accettata · Modifica la 0027

## Contesto

Con la 0027 chi entrava prendeva sempre un posto: il primo libero, o quello
scelto in "Chi sei?" quando ce n'era più d'uno, con il primo già selezionato.
Valeva anche per chi era stato invitato per email: una persona che il
proprietario aveva già messo fra i membri con la sua mail si trovava proposta
come "entra come" un'altra persona, aggiunta a mano, e bastava un tocco per
prendersi le sue quote. Tornare indietro da soli non si può.

## Decisione

- **La mail è già fra i membri** (invito per email in sospeso, o già dentro):
  si entra direttamente come quella persona, senza domande e senza prendere
  posti. Vale sia dal link dell'invito sia dal link di gruppo. Chi è già dentro
  e riapre il link di gruppo va dritto al tracker.
- **La mail non è registrata e si entra dal link di gruppo**: se ci sono posti
  liberi si chiede "Chi sei?", con un posto per riga e in più **"Sono un nuovo
  membro"**. Niente è già selezionato e "Entra" resta spento finché non si
  sceglie. Senza posti liberi si entra e basta, come prima.
- `POST join/<code>/accept` prende `place` (il posto) oppure `new_member`. Con
  posti liberi e nessuno dei due risponde 400: un posto non si assegna mai da
  solo. `GET join/<code>` dice a chi è loggato se è già membro (`member`:
  `active`, `pending` o niente; `tracker_id` se è dentro) e allora non elenca i
  posti. L'invito per email non ha più posti né nell'anteprima né nell'accetta.

## Conseguenze

- Chi è invitato per email è una persona **in più** rispetto ai posti: i posti
  sono le persone aggiunte a mano. Se il proprietario aveva contato l'invitato
  fra le persone, resta un posto di troppo, da togliere in Setup (una persona
  in meno: la sua parte passa agli altri).
- L'invitato per email non eredita le spese già divise: quelle restano sui
  posti. Per far trovare a qualcuno la sua parte già scritta gli si manda il
  link di gruppo, non l'invito.
- Un frontend vecchio in cache che entra dal link senza scegliere riceve il 400
  con il messaggio "Scegli chi sei".

## Alternative scartate

- **Lasciare il primo posto già selezionato**: è l'errore di partenza.
- **Legare l'invito per email a un posto** scelto dal proprietario: tiene
  insieme le due cose, ma è un passaggio in più nel Setup. Si può aggiungere
  dopo senza cambiare questa regola.
