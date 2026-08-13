# Official Announcement Event Classification Design

**Status:** Approved for implementation on 2026-08-02

## Objective

Create a deterministic, research-only event evidence layer from the existing
SSE, SZSE, and BSE announcement metadata. The layer records what kind of
first-party company disclosure was published without inferring sentiment,
materiality, price impact, policy meaning, or a buy/sell direction.

This is the first slice of option A. It improves the provenance available to
the `news_policy` and risk roles, but it does not make either role complete.

## Inputs

The classifier accepts the complete merged `announcement_metadata` dataset
already collected by `DataCollector` before the bounded PDF-download subset is
selected. Each source observation must retain:

- canonical A-share code and exchange;
- first-party provider and HTTPS source URL;
- announcement title, category, publication date, and source observation ID;
- source retrieval time, source hash, coverage, conflicts, and gaps.

No new network endpoint, provider, dependency, token, or license is introduced.

## Output Contract

The pure adapter returns a `CapturedDataset` with:

- `dataset_id`: `official_announcement_events`;
- `dataset_type`: `official_announcement_event`;
- one derived observation for each valid source announcement;
- `evidence_class`: `calculated`;
- `method_version`: `official-announcement-event-v1`;
- `external_transmission_allowed`: `false`;
- inherited first-party provider, source URL, license status, code, exchange,
  effective time, and retrieval time;
- values containing the source observation ID, title, publication date,
  deterministic event types, classification scope, cut-off time, and freshness
  in calendar days at that cut-off;
- a deterministic SHA-256 over the bounded classification input and method
  version, never the PDF body or a raw provider payload.

Coverage, source conflicts, and source gaps propagate. Invalid identity,
missing title/date, future publication date, malformed timestamps, incomplete
coverage, or truncation must remain fail-closed.

## Fixed Multi-Label Taxonomy

Titles are normalized with Unicode NFKC, case folding, and whitespace removal.
Matching uses fixed literal phrases and may emit more than one event type:

- `periodic_report`: annual, semi-annual, or quarterly report disclosures;
- `earnings_disclosure`: earnings forecasts, preliminary results, and earnings
  explanatory meetings;
- `corporate_action_candidate`: dividends, profit distribution, bonus shares,
  capitalization, rights issues, repurchases, cancellations, or share-capital
  changes;
- `financing`: private/targeted issuance, convertible bonds, refinancing, or
  use of raised funds;
- `governance`: board, supervisory board, shareholder meeting, senior manager,
  or articles-of-association disclosures;
- `legal_regulatory`: litigation, arbitration, investigation, penalty,
  inquiry, concern letter, supervision, or disciplinary action;
- `trading_status`: suspension, resumption, delisting, risk warning, or abnormal
  trading fluctuation;
- `other_disclosure`: emitted only when no fixed phrase matches.

The output is a title-metadata classification, not content interpretation. A
`corporate_action_candidate` does not prove terms, ex-date, record date, or
completion and cannot set `corporate_actions_status` to `clear`.

## Integration

`DataCollector` classifies the full merged announcement dataset after the final
data cut-off is known, then adds the derived dataset to `data-snapshot-v1` while
keeping the existing bounded filing-download dataset unchanged.

`SnapshotAnalysisAdapter` replaces `news_policy:not_implemented` with a more
precise gap when event evidence exists:

- `news_policy:first_party_policy_missing` when classifications are complete;
- `news_policy:announcement_classification_missing` otherwise.

`ResearchOrchestrator` attaches derived event source IDs to `news_policy`. The
role remains `insufficient_data` because first-party policy evidence and
content interpretation are still absent. Risk veto remains irreversible and
the final envelope contains no directional buy/sell language.

## Live Evidence

The opt-in live probe checks `603266.SH`, `000858.SZ`, and `920670.BJ`. It may
write only sanitized classification metadata: code, exchange, source hosts,
event-type counts, observation count, cut-off, newest publication date, and
freshness. It must not serialize titles, PDF text, financial values, tokens,
raw payloads, or cache paths.

## Tests and Acceptance

Acceptance requires:

1. RED/GREEN tests for Unicode normalization, multi-label matches, fallback,
   deterministic hashes, three exchanges, freshness, and future-date failure.
2. Dataset tests proving coverage/conflict/gap propagation and no license
   broadening.
3. Collector tests proving classification uses the full merged metadata rather
   than the bounded downloaded subset.
4. Projection and six-role tests proving more precise news evidence while the
   role, risk veto, and final result stay `insufficient_data`.
5. Package, repository-safety, Ruff, compile, focused, and full-suite checks.
6. A fresh sanitized live probe with explicit code, exchange, source, cut-off,
   and freshness evidence.

No broker, account, order, payment, portfolio action, LLM interpretation,
MiroFish call, OCR, or MarkItDown factual fallback is permitted.
