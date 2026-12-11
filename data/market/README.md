# Market observations

Northline enumerates listings from versioned US and Canadian equity directories. Prices attach to matching listings. The current integrations yield partial coverage.

## Capture and replay

The tested runtime is Python 3.12 with system curl 8.4 or later. Run these commands from the project root.

```sh
python3 -m northline.market refresh --archive var/market
python3 -m northline.market inspect --archive var/market --as-of 2026-12-11T08:45:00-05:00
```

Refresh before the report freezes its cutoff. The refresh chooses its own observation time from the system clock. Records enter the archive together after all requests settle. A file date, provider revision date or expected publication time never establishes earlier local availability. Each subsequent capture preserves the version available then, including any corrections to earlier bars.

```python
from datetime import datetime
from pathlib import Path
from northline.market import load_market

result = load_market(datetime.fromisoformat("2026-12-11T08:45:00-05:00"), Path("var/market"))
```

The offline reader chooses the newest capture at or before an aware cutoff. On missing, corrupt, conflicting, future-only or stale evidence it returns `data_failure`. A failed refresh that produced a dated failure record supersedes older snapshots. Capture freshness has an operational limit of 36 hours. The consumer must also check each price date against its own calendar for the last completed regular session in that market.

## 08:20 Eastern pilot collection

Run the desktop job from the project root with the Python environment containing the exchange calendars pinned in `requirements.txt`.

```sh
python -m northline.market pilot --archive var/market
```

On a morning with a regular US or Canadian session, `pilot` makes one fresh collection using the same providers, request limits, writer lock and archive quota as `refresh`. It reopens the exact file that this attempt published, checks its digest and validates its contents. The JSON receipt includes the file and SHA-256, the capture time, the time the writer returned, and the time read-back verification finished. For each country it reports the calendar, whether the market opens, the expected session date, listing count, price counts by session, usable price count and coverage gaps.

Exit 0 and `verified` require active listings and at least one matched close for each country's most recent completed regular session. The capture, write and verification must all fall on the job's Eastern date and finish strictly before 08:45. A closed country can supply evidence of its last completed session on a single-market holiday. The receipt reports input coverage only. The scanner uses the open markets for that day's brief.

`incomplete` means collection, archive verification or a country's evidence check failed. `late` means the attempt started or finished at or after 08:45. A late start skips network access. The writer checks the deadline on both sides of the atomic publication step and discards a late write. A directory lock keeps concurrent replay readers outside that step. If the process stops mid-publication, its staging file identifies the provisional capture so readers skip it. If the write completes in time and read-back verification runs late, the saved capture remains available for historical inspection and the job reports `late`. `markets_closed` skips collection when neither market has a session. All three return exit 2. Inspecting a historical cutoff retains its inclusive timestamp semantics.

## Listing sources and coverage

FinanceDatabase publishes community-maintained equity files, retains delisted rows and documents its upstream exchange and instrument-mapping sources. The refresh reads the public Git reference once, then fetches eleven files at that exact commit. It keeps identifier and currency fields, discards company descriptions, and preserves the original SHA-256 and pinned URL of every downloaded file. Repository copyright © 2023 Jeroen Bouma. [Directory and methodology](https://github.com/JerBouma/FinanceDatabase) · [MIT license](https://github.com/JerBouma/FinanceDatabase/blob/main/LICENSE)

| Country | Listing venue | MIC | Source file codes | Provider suffix |
| --- | --- | --- | --- | --- |
| US | Nasdaq | XNAS | NMS, NGM, NCM | none |
| US | New York Stock Exchange | XNYS | NYQ | none |
| US | NYSE American | XASE | ASE | none |
| US | NYSE Arca | ARCX | PCX | none |
| US | Cboe BZX | BATS | BTS | none |
| CA | Toronto Stock Exchange | XTSE | TOR | .TO |
| CA | TSX Venture Exchange | XTSX | VAN | .V |
| CA | Canadian Securities Exchange | XCNQ | CNQ | .CN |
| CA | Cboe Canada | NEOE | NEO | .NE |

Coverage depends on the chosen equity directory. It can omit recent listings, stale symbols, funds, secondary listings, or entire venues. US exchanges outside the table, including Texas Stock Exchange, IEX, LTSE and NYSE Texas, have no directory adapter. The table covers listing venues only. Separate Canadian trading books and alternative trading systems have no independent quote coverage. A country indicates listing jurisdiction. Currency comes from the listing record, including Canadian USD-denominated issues.

The refresh excludes provider-marked delistings, colliding symbols and contradictory active/delisted rows. It compares provider symbols, names, currency and issue FIGIs across successive successful directory reads. A disappeared symbol receives `missing_unconfirmed` unless the new file explicitly marks it delisted. The archive records changes without linking histories across a rename, transfer or reused ticker.

## Price sources

**Canadian Securities Exchange.** The exchange publishes downloadable daily summaries for personal, non-commercial historical use. The refresh reads the published index and selects the newest available weekday dated before the Toronto capture date, looking back at most seven calendar days. It validates the date in the report header, then joins the instrument name and symbol to a unique directory issue and uses that listing's currency. Canadian class separators can differ between the report and directory. Both symbols are preserved. A traded row needs positive volume, a valid high and low, and a close within that range. Bid/ask-only rows, implausible closes and unresolved identities are omitted. Price fields are factual excerpts in the private archive. [Activity summaries](https://thecse.com/market-activity/activity-summaries/) · [Site terms](https://thecse.com/site-terms/)

The CSE-listed report supplies a venue close for XCNQ. The other-listed report describes trades executed on the CSE in issues listed elsewhere. For those rows `exchange` comes from the directory, `trading_venue=XCNQ`, and `kind=venue_daily_close`. A venue close can differ from the official primary exchange close. Both reports use unadjusted prices and have no corporate-action history in this archive.

**US public price sample.** The free Sharadar API serves a limited public sample. The refresh first intersects accessible recent symbols with the independently downloaded US directory, then takes the alphabetically first match with an issue FIGI. It requests one ticker's prior 100 calendar days and validates the active stocks metadata row, common-stock classification, issuer name, symbol, listing MIC, currency and composite FIGI. An identity mismatch withholds the series. This subset conveys price availability only and does not rank listings. Data from [Sharadar.com](https://sharadar.com/). [End-of-day prices](https://sharadar.com/docs/stocks) · [Issue metadata](https://sharadar.com/docs/tickers) · [Personal use license](https://sharadar.com/terms)

US price rows use the as-traded official close. Historical bars use the provider's split- and stock-dividend-adjusted `close` from one retrieval version. `closeunadj` is preserved for the same session. The series excludes cash-dividend and spinoff adjustments. The refresh separately obtains actions over the series window. For each session it divides the raw close by the product of all subsequent effective split ratios, including reverse splits, and compares this with the provider's adjusted close. With a unit factor the two closes must agree exactly. For a non-unit factor the operational rounding allowance is the lesser of half a US cent and 0.01 percent of the recomputed adjusted close. An unsupported action, missing split-session close or unexplained factor flags the basis as unverified. The consumer must require a verified basis and a consecutive expected-session sequence ending on the latest completed session before using a paper timing observation. [Action definitions](https://sharadar.com/docs/actions)

## API contract

| Field | Meaning |
| --- | --- |
| `status` | `partial` when at least one directory yielded active rows. `data_failure` when no usable directory or eligible capture exists. `complete` is reserved for verified comprehensive coverage. |
| `snapshot_at`, `snapshot_id` | Whole-capture availability time in UTC and SHA-256 of the compressed immutable file. The archive cutoff compares these capture times inclusively. |
| `markets` | One row per supported MIC containing `country`, `exchange`, `name`, `listing_count`, `priced_count`, `listings`, `prices`, `directory_complete`, `delisted_provider_symbols` and `changes`. Directory completeness means all configured files parsed successfully. |
| Listing | `symbol` keeps provider punctuation after removing the Canadian market suffix. `provider_symbol` preserves the full source symbol. `name`, `currency`, `source_id`, `composite_figi` and `equity_verified` describe the issue. The equity flag requires confirming metadata from a second provider. |
| Price | `symbol` joins to the listing inside its market. `provider_symbol` is the price publisher's spelling. `country`, `exchange`, `currency`, `session_date`, `interval`, `close`, `adjustment`, `kind`, `source_id` and `available_at` describe the observation. Canadian prices also specify `trading_venue`. |
| `daily_history` | At most one series with `country`, `exchange`, `symbol`, `provider_symbol`, `currency`, `issue_type`, `equity_verified`, `composite_figi`, `interval=1d`, `adjustment=split_adjusted`, `source_id`, `identity_source_id`, `available_at`, `basis`, and oldest-first `bars`. |
| Bar | `session_date`, `close`, `close_unadjusted`, `provider_updated_date`, `available_at`. The daily period and the provider's date-only revision are separate from the exact first local retrieval time of this version. Prices and ratios are decimal strings. |
| `basis` | `verified`, `method`, provider definition `source_url`, `actions_source_id`, normalized `actions`, effective `splits` with `session_date` and `ratio`, and reconciliation `gaps`. |
| `sources`, `gaps` | Source IDs resolve locally to original URLs, byte hashes and UTC retrieval times. Directory files also have a commit version, CSE reports have session and omission counts, and US metadata includes the matched issue. Gaps are human-readable strings. |
| `scoped_gaps` | Each fact has a `message`, a `country` of `US`, `CA`, or null for common coverage, and an optional listing MIC in `exchange`. A null exchange applies at country or archive level. |

For a single-country brief, include facts whose country matches the open market and facts with a null country. Directory failures carry the listing MIC. A CSE-listed report failure belongs to XCNQ. The CSE other-listed report spans multiple Canadian listing venues and carries a null MIC. A series-specific split discrepancy carries the series' listing MIC. The reader derives these scopes for known messages in older v1 captures in memory. Their original `gaps` text and file hashes remain available for replay. Unclassified legacy text appears only in `gaps`.

## Bounds and storage

One refresh uses at most 19 HTTPS GETs, with no retries, pagination, account setup or paid requests. The platform curl timeout is ten seconds per request. Directory bodies are limited to 9 MB each, CSE bodies to 2 MB and each US sample to 320 KB. Immutable compressed JSON goes under the ignored `var/market/` directory. Raw response bodies are discarded after parsing. Use the same private archive for recurring captures. Personal-use price records stay outside Git and shared reports.

A file lock serializes writers. Repeating `refresh` within 15 minutes reuses a valid capture with usable directory coverage. After an all-source failure, the next explicit refresh immediately attempts a new bounded capture. Each saved attempt, including a failure, counts toward the archive quota. Invalid or incompatible captures also stay in the archive. Atomic publication prevents partial files from entering replays. Each file is capped at 16 MiB compressed and 48 MiB expanded. Collection stops at 512 snapshots or 512 MiB of compressed captures, whichever comes first. Rotate to a new private directory at that point and retain the old path for earlier replays. The reader checks checksums, declared source URLs, availability times, issue identity, price and revision dates and split evidence.
