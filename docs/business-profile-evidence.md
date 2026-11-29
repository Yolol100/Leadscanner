# Optional business-profile evidence contract (release candidate)

This is an offline evidence classifier, not a Google Maps or ChatGPT Business Hub provider. It does not change discovery, approved counts, private storage, workflow triggers or historical suppression. The existing lead-only scope remains authoritative. No production caller is activated by this change.

After verified private readback, the controller may route a separate profile check to the SEO specialist. The specialist must first check the current country/type/industry eligibility and obtain lawful, authorized, exact-business evidence. Google Search/Maps may be inspected through an authorized public route; no automated scraping or paid provider is enabled. Never extract data from Business Hub or use it for prospect discovery. Use permitted public profile evidence or owner-authorized evidence instead. A generic claim link, AI mention, place business status or lack of a badge is not evidence of unclaimed ownership.

| Evidence | Status |
| --- | --- |
| No check | NOT_RUN |
| Unavailable, conflicting, unauthorized, or unmatched evidence | UNKNOWN |
| Bounded completed lookup, no matching result | NOT_FOUND (not proof of absence) |
| Listing found, claim status unknown | FOUND_CLAIM_UNKNOWN |
| Explicit matching claim action | CLAIM_AVAILABLE (not proof of no owner) |
| Explicit confirmed unclaimed status | UNCLAIMED |
| Explicit confirmed claimed status or ChatGPT blue verified badge | CLAIMED |

Eligibility is separate: POTENTIALLY_ELIGIBLE, INELIGIBLE, UNKNOWN. As of 2026-11-30, OpenAI supports eligible ecommerce/online service businesses outside the US, but local stores and restaurants may claim only an existing US listing. Recheck official policy each round; no permanent country allowlist. Google generally requires in-person contact (exceptions apply). Do not silently expand the target scope to online-only companies.

A specialist records source, date, exact identity match, eligibility, observed status, uncertainty and concrete information gaps privately against the existing evidence key, only through a compatible authorized private schema with readback. The controller handles service suitability and actual interest separately. No purchase score, pricing, account claim, contact, mailing, or public prospect evidence.

Activation requires verified source/provider access, budget, schema and private readback, a bounded authorized live acceptance test, regression testing, and explicit release. The offline unit tests are synthetic only.

Official references:
- https://support.google.com/business/answer/2911778
- https://support.google.com/business/answer/13763036
- https://developers.google.com/maps/documentation/places/web-service/data-fields
- https://openai.com/index/introducing-businesses-chatgpt/
- https://help.openai.com/en/articles/20001635-setting-up-your-business-on-chatgpt
- https://openai.com/policies/businesses-in-chatgpt-terms/
