# Webactueel Customer Acquisition - ontwerp en uitvoeringscontract

Status: ontwikkelbranch; niet samengevoegd of live geactiveerd. De bestaande Leadscanner blijft de enige eigenaar van ontdekking, officiële verificatie en historische uitsluitingen. Deze afzonderlijke laag beheert uitsluitend commerciële voorbereiding en opvolging van reeds geverifieerde leads.

## Doelketen

1. **Verifiëren:** importeer uitsluitend een volledig gekoppelde Approved-run met overeenkomstige LeadHistory- en WebsiteEvidence-readback. De volledige run moet slagen via het bestaande verify_private_batch-contract.
2. **Dubbelen en uitsluitingen:** gebruik de actuele DedupeRegistry/HMAC-snapshot en bestaande LeadHistory/DraftQueue. Filter uitsluitend de eigen verified_lead-rijen van de huidige run uit de suppressiesnapshot; ontbrekende bron, bounce, klacht, opt-out of eerdere contactstatus blokkeert.
3. **Kans beoordelen:** een vakbevinding is geen koopintentie. SEO/UX-signalen zijn aanwijzingen. Een eigenaar bevestigt per bedrijf een concrete observatie, exacte bronpassage, officiële URL, datum, bewijs-hash en één passende dienst. Geen koopscore, omzetclaim of automatisch aanbod.
4. **Contactrechten:** verifieer de ontvanger, het kanaal, het doel, de juridische route, bewijsbron, AVG-grondslag waar persoonsgegevens worden verwerkt, informatieplicht en bezwaar-/afmeldstatus. Een openbaar info@- of contact@-adres is uitsluitend contactidentiteit en geen toestemming.
5. **Bericht:** maak hoogstens één individueel, feitelijk en brongebonden Gmail-concept. Geen generieke bulkcampagne, trackingpixel, verzonnen naam, onbewezen probleem, prijsclaim of niet-bestaande audit/video.
6. **Verzending:** Gmail-concepten worden niet automatisch verzonden. De eigenaar controleert ontvanger, afzender, onderwerp, volledige tekst en contactbewijs en verstuurt handmatig vanuit Gmail. Alleen daarna mag de echte Gmail-message-ID als MANUALLY_SENT worden geregistreerd.
7. **Opvolging:** verwerk echte antwoorden, offertes, opdrachten, bounces en afmeldingen. Een bezwaar of opt-out wordt direct een permanente suppressie in de acquisitielaag en wordt bij toekomstige Leadscanner-runs ook in de bestaande uitsluitingsbron verwerkt via de daarvoor geautoriseerde procedure.

## Contactrechten - fail closed

De actuele Nederlandse Telecommunicatiewet, artikel 11.7, is het uitgangspunt. Elektronische commerciële berichten vereisen in beginsel voorafgaande toestemming. Er zijn beperkte uitzonderingen, waaronder de eigen-klantuitzondering voor soortgelijke producten/diensten en de specifieke zakelijke-contactgegevensroute uit artikel 11.7(3)(a). De zakelijke uitzondering wordt hier alleen geaccepteerd na bewijs dat het adres uitdrukkelijk voor ongevraagde commerciële berichten is bestemd én een afzonderlijke juridische beoordeling. Een publiek bedrijfsadres alleen is nooit voldoende.

Toegestane routes in deze implementatie:

- EXPLICIT_CONSENT: aantoonbare, voorafgaande toestemming voor Webactueel, e-mail en direct marketing; niet ingetrokken en binnen de geldigheidsduur.
- EXISTING_CUSTOMER_SIMILAR_SERVICE: aantoonbare eerdere verkoop door Webactueel, een eigen soortgelijke dienst, opt-out bij verkrijging én in ieder bericht, en geen bezwaar.
- DESIGNATED_BUSINESS_ADDRESS: uitsluitend een rechtspersoon met een aantoonbaar voor ongevraagde commerciële e-mail bestemd adres en legal_review_status=PASS. Eenmanszaak, vof, maatschap, natuurlijk persoon en onbekende rechtsvorm worden niet via deze route vrijgegeven.

Voor persoonsgegevens is daarnaast een afzonderlijke AVG-grondslag nodig. Gerechtvaardigd belang vereist een vastgelegde en goedgekeurde belangenafweging (LIA), noodzakelijkheid en een werkend bezwaarproces. De privacy-informatie uit artikel 13/14 AVG moet zijn verstrekt of een concrete wettelijke uitzondering moet zijn beoordeeld. Onbekend is niet toegestaan. Een bezwaar, afmelding, bounce of klacht blokkeert opvolging.

## Gmail en berichtregels

- Alleen create_draft; deze code bevat geen send-functie, campagneplanner, automatische opvolging of SMTP-route.
- Het concept bevat één handmatig bevestigde bevinding, de bron-URL en een eenvoudige afmeldinstructie.
- De afzender moet overeenkomen met een geverifieerd Gmail-verzendadres van de gekoppelde mailbox.
- Geen persoonsgegevens van eigenaren verzamelen als bedrijfsgegevens volstaan.
- Geen prijs opnemen zolang het actuele aanbod/prijskader niet afzonderlijk is goedgekeurd.
- DRAFT_CREATED betekent alleen dat Gmail het concept heeft opgeslagen. SENT vereist een echte Gmail-message-ID, tijdstip en handmatige verzendbevestiging.

## Privéregister

Het nieuwe Google Sheets-bestand Webactueel Acquisitie - PRIVE bevat zes private tabellen: Pipeline, OpportunityReview, ContactRights, OutreachDrafts, ActivityLog en Suppression. Het bestand is privé voor de eigenaar. De bestaande Leads-registers blijven ongewijzigd en behouden hun huidige betekenis. Prospectdata, e-mailadressen, contactbewijzen en concepten horen nooit in GitHub, publieke Actions-logs of openbare rapporten.

## Grenzen van deze release

- Geen nieuwe leads zoeken of bestaande leadrecords herschrijven in deze module.
- Geen automatische juridische beoordeling: de code valideert verplichte bewijsvelden, maar een menselijke eigenaar beoordeelt de juridische route.
- Geen automatische Gmail-verzending, bulkverzending of scheduled campaign.
- Geen live import, echte prospects, Gmail-drafts of berichten in deze ontwikkelrelease.
- Productieactivering vereist een afzonderlijke release/PR, live bronreadback, Google/Gmail-koppeling en eigenaarcontrole.

## Primaire juridische bronnen

- Telecommunicatiewet artikel 11.7, geldend vanaf 1 juli 2026: https://wetten-overheid.nl/wet/BWBR0009950/artikel/11.7
- KVK, direct marketing en regelgeving: https://www.kvk.nl/over-kvk/direct-marketing-en-regelgeving/
- Autoriteit Persoonsgegevens, direct marketing: https://autoriteitpersoonsgegevens.nl/themas/internet-telefoon-tv-en-post/direct-marketing
- Autoriteit Persoonsgegevens, grondslagen: https://autoriteitpersoonsgegevens.nl/nl/onderwerpen/avg-voor-het-mkb/stap-2-bepaal-u-deze-gegevens-mag-gebruiken

Deze bronnen zijn beleidsinputs; dit document is geen juridisch advies. De contactgate kiest bewust voor een conservatieve vrijgave en behandelt twijfel als blokkade.
