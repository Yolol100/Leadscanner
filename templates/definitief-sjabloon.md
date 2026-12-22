# Definitief e-mailsjabloon — Leadflow (de enige versie)

Vastgesteld: 22 december 2026, op Andrew's akkoord ("oke nu gaan we dit houden").
Dit vervangt het oude Google-sjabloon; dat staat bewaard als
`definitief-sjabloon-oud-google-versie-backup-2026-12-22.md`.
Stijl: kort (±100 woorden), platte tekst, geen opmaak/design, u-vorm.
Eén echte observatie + één kleine vraag. Verzenden blijft UIT.

---

**Onderwerp:** ChatGPT-profiel van [bedrijfsnaam]

Goedendag [naam],

Ik vroeg ChatGPT om een [dienst] in [plaats]. Wat mij opviel: [observatie].

ChatGPT heeft nu bedrijfsprofielen, net als Google. Wie zijn profiel claimt, beheert zelf zijn gegevens en ziet hoe vaak ChatGPT hem noemt en naar zijn website verwijst. Later kunt u er ook uw producten aan koppelen — ook vanuit WooCommerce — en een eigen assistent testen vóór hij live gaat.

Ik heb gratis nagekeken wat ChatGPT vandaag over [bedrijfsnaam] zegt. Zal ik u in een paar regels sturen wat klopt en wat niet?

Antwoord 'ja' en ik stuur het. Antwoord 'nee' en u hoort nooit meer iets.

Andrew Baeten
Webactueel

---

## Hoe de placeholders werken

| Placeholder | Waar komt de waarde vandaan | Automatisch? |
|---|---|---|
| `[bedrijfsnaam]` | Leadregister (Sheets) | Ja |
| `[plaats]` | Leadregister (Sheets) | Ja |
| `[dienst]` | Leadregister — branche in gewone taal (bijv. "loodgieter") | Ja |
| `[naam]` | Alleen als de persoon echt is geïdentificeerd in het register | Nee — anders wordt de hele aanhef "Goedendag," zonder naam; nooit raden |
| `[observatie]` | Eén echt feit: óf uit de website-scan (facts_json, met letterlijk citaat + bron-URL), óf uit de handmatige ChatGPT-controle (vaste vraag "Wat is een goede [dienst] in [plaats]?", antwoord letterlijk genoteerd, met datum) | Half — zie regels |

Regels:
- Max 1–2 echte feiten per mail. Elk feit gecontroleerd vóór een concept definitief wordt.
- Sterkste observatievorm, alleen als de ChatGPT-controle het echt aantoont
  (komt direct na de openingszin "Ik vroeg ChatGPT om een [dienst] in [plaats]"):
  "andere bedrijven werden wel genoemd, maar [bedrijfsnaam] niet."
- Geen feit = geen concept. De lead gaat dan naar `needs_manual_check`, er wordt niks verzonnen.
- De generator rendert alleen dit sjabloon en alleen deze placeholders; uitkomst komt als concept in de DraftQueue.
- Eén mail per bedrijf. Geen bijlagen, geen plaatjes, geen links, geen trackingpixel.
- Alleen versturen als Andrew de verzendpoort aanzet (SEND staat standaard uit).
- Juridische grens apart: art. 11.7 Telecommunicatiewet / info@ — Andrew's besluit vóór verzenden ooit aan gaat.
