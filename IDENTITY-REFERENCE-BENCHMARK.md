# Private identity-reference benchmark (shadow only)

This does not change lead verification, historical exclusions, the production
command workflow or any publication decision. It compares the current
independent_identity signal with that signal OR the new organization diagnostic
on exactly the same saved HTML. Neither signal proves legal identity or
email deliverability.

## Dataset contract and execution

- Fixed quotas: 60 ordinary matches, 60 trade/legal-name matches, 300 verified
  nonmatches (include hard near-name negatives), 30 genuinely ambiguous pairs.
  These are case pairs, not necessarily 450 independent businesses.
- The separate private reference process must independently establish each
  label using authoritative evidence (e.g. verified register identity and
  domain ownership evidence), without seeing either scanner's prediction.
  Conflicts stay UNKNOWN. Do not reuse a scanner's prior decision as truth.
  Freeze cohort selection, evidence references and labels before evaluation.
  Record the sampling frame, selection method, distributions and any missing
  or inaccessible observations in the private sampling record. Fixed quotas
  alone do not establish representativeness. No scraping of suppressed records,
  new contact discovery or email activity is authorized by this tool.
- JSON fields are defined in scripts/identity_reference_benchmark.py:
  schema=1, kind=independent_reference, cohort_ref, sampling_ref, frozen_at,
  cases. Each case has an opaque ID, entity and reviewer references, stratum,
  label (MATCH/NONMATCH/UNKNOWN), company, website, captured HTML and its
  SHA-256, capture_at/labelled_at UTC timestamps, and private label reference
  with its evidence SHA-256. All timestamps precede the freeze. Use one label
  record per pair. Reference evidence itself stays private.
- Supply a separately pinned SHA-256 for the complete file (max 128 MiB;
  max 1,000,000 UTF-8 bytes per HTML snapshot). Keep the file outside the
  checkout, never commit it, upload it to a public Actions run, or log its
  contents. Run from an authorized private environment:
  `PYTHONPATH=scripts python3 scripts/identity_reference_benchmark.py --input /private/reference.json --sha256 OWNER_PINNED_DIGEST`.
  There is no automatic acquisition or registry write.
- The output contains aggregate confusion matrices, precision, recall,
  false-positive rate, per-stratum and distinct-entity counts, paired gains,
  losses and ambiguous signals. A sample gate requires positive gain including
  alias gain, no loss, no false positive, no unknown signal and no unobserved
  case. It never grants production acceptance: a digest and declarations do
  not authenticate reviewer/source independence. Correlated pairs and
  deliberate oversampling preclude interpreting these figures as population
  error rates without a validated sampling design.
- Synthetic CI tests exercise 450 generated pairs, duplicates, tampering,
  negative/unknown errors and failed parsing. Synthetic evidence must never
  count as a real independent benchmark or be used to inflate a quality score.
  The existing production workflow remains unchanged.
