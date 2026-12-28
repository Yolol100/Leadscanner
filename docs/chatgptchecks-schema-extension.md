# ChatGPTChecks schema extension

The ChatGPTChecks tab may use the original eight columns:

company, website, datum, vraag, antwoord, genoemd, model, zoekmodus

For a no-mail decision, append these three columns in this exact order:

- link_naar_eigen_site: exact URL quoted in that check's antwoord; blank if no URL is present.
- link_werkt: explicit "ja" only after confirming the URL opens successfully; otherwise "nee" or blank.
- gegevens_correct: explicit "ja" only when the check confirms the business data is not wrong or outdated; otherwise "nee" or blank.

The preview reader accepts the legacy eight-column header for backwards compatibility. Legacy rows cannot qualify for no-mail because the added evidence fields are blank. New-format rows use the eleven-column header. Never infer or autofill these values.

A no-mail outcome requires three recent, consistent checks, at least two checks marking the business as mentioned, and at least two of those checks each containing a URL that appears literally in the answer, matches the registered website host (www is normalized), and explicitly has link_werkt=ja and gegevens_correct=ja.

No-mail outcomes are counted separately and never appended to DraftQueue. Missing or ambiguous evidence never qualifies.
