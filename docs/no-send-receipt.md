# No-send ontvangstproef

Dit is een **niet aangesloten** controllerinterface voor één fictieve ontvangstproef,
geen e-mailverificatie. Geen HTTP-endpoint, SMTP/IMAP, operatie op het leadregister,
sleutels, adressen, persoonsgegevens of ruwe HMAC. Draai geen n8n-flow voor deze proef.

Een toekomstige adapter mag pas worden aangesloten nadat de beheerder de exacte
route, omgeving, controllerversie/commit, technische identiteit, rechten,
bewijsreferentie en tijdvenster heeft bevestigd. De aanroepende transportlaag moet
de principal onafhankelijk authenticeren en de grant uit geautoriseerde
deploymentconfiguratie halen, nooit uit requestvelden. De code controleert het
contract, maar verleent zelf geen bevoegdheid en attesteert geen deployment.

- Grant: ondoorzichtige route-, principal-, beheerder-, bewijs- en test-ID's
  (UUIDv4); commit, versie, `isolated` of `staging-no-send`; uitsluitend
  `receipt:read` en `receipt:test`; expliciete UTC-geldigheid van maximaal 24 uur.
- Request: exact test-ID, versie en SHA-256 van het vaste synthetische testrecord.
  Geen vrije payload. Met afwijking, verlopen grant of replay volgt geen nieuw bewijs.
- Opslag: een atomaire unieke claim op het test-ID. Alleen test-ID en
  receipt-digest worden opgeslagen. Gebruik voor SQLite een vooraf ingerichte
  afgeschermde map en lokaal, duurzaam volume. Deel geen SQLite-bestand over
  netwerkbestandssystemen; een meerknoopsdeployment vereist een eigen atomaire
  store die dezelfde interface en unieke claim afdwingt.
- Readback: afzonderlijke aanroep leest dezelfde receipt terug en vergelijkt die
  met de actuele, geverifieerde grant. Geen capability-afleiding uit deze test.

Offline: `PYTHONPATH=scripts python3 -m unittest discover -s tests -p 'test_no_send_receipt.py' -v`.
Geen deployment of run op een echte mailbox. Terugdraaien van uitsluitend de code
kan met een revert van de PR; geen register of bestaande receipt-opslag wijzigen.
