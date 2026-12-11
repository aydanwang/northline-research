# SEC annual filing observations

An explicit refresh samples one issuer and reports its US-GAAP net income or loss and net cash provided by or used in operating activities. Each value is the issuer's reported USD amount for its stated period. The slice performs no calculation, comparison, ranking or trade evaluation.

## Capture and replay

Run from the checkout with the project's Python 3.12 environment and the calendar dependency in `requirements.txt`. For an optional capture against existing market coverage, set `EDGAR_OPERATOR_CONTACT` to the operator's actual public contact for the SEC User-Agent.

```sh
python3 -m northline.filings refresh --universe verified-market --market-archive var/market --archive var/filings --contact "$EDGAR_OPERATOR_CONTACT"
python3 -m northline.filings show --archive var/filings
python3 -m unittest discover -s tests -p test_filings.py -v
```

The `verified-market` universe reads the latest validated local market snapshot available when selection begins. The reader checks its checksum, source receipts and issue identity and applies its 36-hour freshness limit. A candidate needs a verified active USD domestic common-stock listing and an official unadjusted close for the latest completed regular US session. The sampler selects one candidate by ticker, then listing MIC, before making any SEC request. It supports XNAS (Nasdaq), XNYS (NYSE) and XASE (NYSE American). An unusable archive or an empty selection produces a dated gap and zero SEC requests.

The SEC listing map must contain exactly one row for that ticker and exchange, with a positive CIK and a matching issuer name. Ticker spelling and punctuation must agree exactly. Name comparison ignores case, whitespace and punctuation and retains legal suffixes. The submissions response must agree on CIK and name and contain the ticker–exchange pair exactly once. An ambiguity, identity mismatch or provider denial ends the attempt for that issue. The archive records the gap for offline replay.

The default `listing-map` universe samples the SEC CIK, ticker and exchange file directly. It filters to Nasdaq, NYSE and NYSE American, then takes the first row sorted by ticker, numeric CIK, exchange and issuer name. The SEC cautions that its mapping has limited accuracy and scope. [SEC issuer mapping and fair access](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data)

An explicit `refresh --universe annual-frame --contact "$EDGAR_OPERATOR_CONTACT"` selects from the SEC's USD net income frame for the preceding calendar year. Among rows with a US location, it takes the lowest numeric CIK, irrespective of the amount, and the first supported ticker–exchange pair in that issuer's official submissions mapping. An unmapped issuer leaves a gap. Membership requires reporting the frame concept. All three selection methods use public data independently of the teaching index. [SEC submissions and XBRL APIs](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)

Each refresh allows four sequential GETs, a one-second wait before each, a 15-second socket timeout and at most 4 MiB retained per response. Redirects and automatic retries are disabled. A denial or rate-limit response stops collection. A missing concept (HTTP 404) permits the other concept request within budget. One writer at a time may use an archive. At 16 captures, preserve the existing archive and supply another directory with `--archive`. The reader opens local files only.

## Evidence and availability

The sampler selects the latest reporting period among recent 10-K and 10-K/A submissions accepted by the time of the submissions response. For the same period, the latest acceptance wins. Each concept must match the selected accession, form, report end and currency. It accepts full calendar and 52/53-week fiscal years (364, 365, 366 or 371 days inclusive). Duplicate identical facts collapse. Missing, conflicting, quarterly and transition-period values cannot fill an annual observation. An amendment without the relevant XBRL fact leaves a gap. This slice omits other currencies, Canadian listings, interim reports, custom tags and older submissions outside the recent window.

Each completed refresh atomically adds a UTC-stamped directory under ignored `var/filings/`. Its `raw/` directory contains received JSON bodies and a `sources.json` request ledger. Its `normalized/filings.json` records the selection method, capture time, observations and gaps. A failed HTTP request contributes its status to the ledger. Facts use the completion time of the capture as their archive observation time. A later capture can carry a correction to the same accession or a new accession for an amendment. Earlier snapshots retain the original evidence.

`northline.filings.load_filings(as_of, archive)` accepts an aware datetime and the archive root. It returns the latest completed capture at or before the cutoff. A missing capture, unreadable capture or capture without usable facts returns status `unavailable`, an empty `facts` list and a `gaps` list. A sample with any usable facts returns `partial`. When market selection succeeds, `market_issue` records the market snapshot SHA-256 and timestamp, listing MIC, ticker, name, composite FIGI, close, currency, session date and price availability. This selection record remains available if the SEC then denies the request. A failed refresh stays visible until a subsequent capture, and readers can still replay previous cutoffs. The CLI exits with status 1 when it has zero facts.

To replay a specific cutoff, use `python3 -m northline.filings show --archive var/filings --as-of 2026-12-11T14:00:00Z` with the desired timestamp and timezone.

| Fact fields | Meaning |
| --- | --- |
| `cik`, `issuer`, `ticker`, `exchange` | Ten-digit issuer key and the mapping observed at capture |
| `taxonomy`, `concept`, `value`, `unit` | SEC standard concept, JSON numeric reported value and currency |
| `period_start`, `period_end` | Inclusive financial period in ISO date format |
| `form`, `accession`, `source_url` | Filing type, exact accession and official filing index |
| `accepted_at`, `observed_at` | SEC submissions acceptance timestamp and local archive timestamp, both UTC |

On December 11, 2026, the local listing-map capture at 06:31:19 UTC received HTTP 403 from the mapping endpoint. The separate annual-frame capture at 06:32:18 UTC received HTTP 403 from the frame endpoint. Both ended after one request and yielded zero real facts. The offline tests use synthetic fixtures and cover availability, late filings, amendments, provider corrections, identity, units and failure handling.
