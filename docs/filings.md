# SEC annual filing observations

An explicit refresh samples one issuer and reports its US-GAAP net income or loss and net cash provided by or used in operating activities. Each value is the issuer's reported USD amount for its stated period. The slice performs no calculation, comparison, ranking or trade evaluation.

## Capture and replay

Run from the checkout with Python 3.9 or later on macOS or Linux. Supply the operator's public contact for the declared SEC User-Agent.

```sh
python3 -m northline.filings refresh --contact "$EDGAR_OPERATOR_CONTACT"
python3 -m northline.filings show --as-of 2026-12-11T14:00:00Z
python3 -m unittest discover -s tests -p test_filings.py -v
```

The default universe is the SEC CIK, ticker and exchange file. The sampler filters to the SEC labels Nasdaq, NYSE and NYSE American, then takes the first row sorted by ticker, numeric CIK, exchange and issuer name. It checks the CIK and ticker–exchange pair against the issuer's submissions. This is a sample of the mapping on the capture date. The SEC cautions that its mapping has limited accuracy and scope. [SEC issuer mapping and fair access](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data)

An explicit `refresh --universe annual-frame --contact "$EDGAR_OPERATOR_CONTACT"` selects from the SEC's USD net income frame for the preceding calendar year. Among rows with a US location, it takes the lowest numeric CIK, irrespective of the amount, and the first supported ticker–exchange pair in that issuer's official submissions mapping. An unmapped issuer leaves a gap. Membership requires reporting the frame concept. Both selection methods use public issuer data independently of the teaching index. [SEC submissions and XBRL APIs](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)

Each refresh allows four sequential GETs, a one-second wait before each, a 15-second socket timeout and at most 4 MiB retained per response. Redirects and automatic retries are disabled. A denial or rate-limit response stops collection. A missing concept (HTTP 404) permits the other concept request within budget. One writer at a time may use an archive. At 16 captures, preserve the existing archive and supply another directory with `--archive`. The reader opens local files only.

## Evidence and availability

The sampler selects the latest reporting period among recent 10-K and 10-K/A submissions accepted by the time of the submissions response. For the same period, the latest acceptance wins. Each concept must match the selected accession, form, report end and currency. It accepts full calendar and 52/53-week fiscal years (364, 365, 366 or 371 days inclusive). Duplicate identical facts collapse. Missing, conflicting, quarterly and transition-period values cannot fill an annual observation. An amendment without the relevant XBRL fact leaves a gap. This slice omits other currencies, Canadian listings, interim reports, custom tags and older submissions outside the recent window.

Each completed refresh atomically adds a UTC-stamped directory under ignored `var/filings/`. Its `raw/` directory contains received JSON bodies and a `sources.json` request ledger. Its `normalized/filings.json` records the selection method, capture time, observations and gaps. A failed HTTP request contributes its status to the ledger. Facts use the completion time of the capture as their archive observation time. A later capture can carry a correction to the same accession or a new accession for an amendment. Earlier snapshots retain the original evidence.

`northline.filings.load_filings(as_of, archive)` accepts an aware datetime and the archive root. It returns the latest completed capture at or before the cutoff. A missing capture, unreadable capture or capture without usable facts returns `{"status": "unavailable", "facts": [], "gaps": [...]}`. A sample with any usable facts returns `partial`. A failed refresh stays visible until a subsequent capture, and readers can still replay previous cutoffs. The CLI exits with status 1 when it has zero facts.

| Fact fields | Meaning |
| --- | --- |
| `cik`, `issuer`, `ticker`, `exchange` | Ten-digit issuer key and the mapping observed at capture |
| `taxonomy`, `concept`, `value`, `unit` | SEC standard concept, JSON numeric reported value and currency |
| `period_start`, `period_end` | Inclusive financial period in ISO date format |
| `form`, `accession`, `source_url` | Filing type, exact accession and official filing index |
| `accepted_at`, `observed_at` | SEC submissions acceptance timestamp and local archive timestamp, both UTC |

On December 11, 2026, the local listing-map capture at 06:31:19 UTC received HTTP 403 from the mapping endpoint. The separate annual-frame capture at 06:32:18 UTC received HTTP 403 from the frame endpoint. Both ended after one request and yielded zero real facts. The offline tests use synthetic fixtures and cover availability, late filings, amendments, provider corrections, identity, units and failure handling.
