# Private option observations

This collector takes one historical US equity option sample for paper research. It never submits orders, connects to a broker, starts a service or changes the morning schedule. Historical bids and asks cannot establish a fill.

## Availability

**The no-key feed cannot supply the latest close for the 08:45 Eastern cutoff.** [Market Data's release policy](https://www.marketdata.app/docs/account/data-freshness/) makes a session's option quotes historical at the next trading session's open plus one second, normally 09:30:01 Eastern. Friday's close typically becomes available on Monday morning. The collector waits for that boundary by refusing early requests without making a network call. It never falls back to an older session. Before that time, only a separately authorized, already observed local export can supply the prior close.

The [public API](https://www.marketdata.app/docs/api/authentication/) currently unlocks historical options on one demo underlying, AAPL. The ticker comes exclusively from the market archive. No command accepts a ticker. A different selection may have no free coverage. A denial, empty response, rate limit or data error ends the attempt. No sign-up, key, subscription or paid fallback is used.

The [terms](https://www.marketdata.app/terms/) allow automated use through the documented API and private storage for personal, non-professional use subject to applicable exchange terms. Keep captures and backups accessible only to the owner, outside Git, shared drives and public links. Do not redistribute the data. Respect the provider's deletion requirements when access or licensing ends. An anonymous demo does not establish permanent access rights. Import only material authorized for this private use and retention.

Other feeds were unsuitable for this path. A December 11, 2026 check of the [alternative EOD demo](https://eodhd.com/lp/us-stock-options-api/) returned bid timestamps outside the quoted session and asks without UTC offsets. A [public daily table](https://www.dolthub.com/docs/products/dolthub/continuous-integration/getting-started/) has dates without quote instants. Neither feeds the archive.

## One capture and offline replay

Use the registered Python 3.12 environment from the project root with an existing `var/market` archive. Run one of the two refresh forms. The import file must be outside the dedicated option archive.

```sh
.venv/bin/python -m northline.option_chain refresh
.venv/bin/python -m northline.option_chain refresh --import-json var/private/options-export.json
.venv/bin/python -m northline.option_chain inspect --as-of 2026-12-11T15:45:00-05:00
.venv/bin/python -m unittest tests.test_option_chain
```

Both commands accept `--archive` (default `var/options`) and `--market-archive` (default `var/market`). The CLI prints provenance, gaps and a count. Exit 0 means a verified partial sample and exit 2 means unavailable or invalid. Inspection and import are offline.

For a caller that already has the validated market snapshot, use `northline.option_chain.refresh(archive, market, *, import_path=None, publish_before=None)`. It returns a path or raises `RuntimeError`. The optional aware deadline is exclusive, including the publication check. Pass the result of `load_market(as_of, market_archive)` to `load_chain(as_of, archive, market)` at the same aware cutoff. A successful read returns `status="partial"`, `contracts`, `sources`, `gaps`, `underlying`, `quote_kind="prior_close"`, `session_date`, `observed_at`, `snapshot_at`, `snapshot_id`, `market_snapshot_at` and `market_snapshot_id`. A gap that invalidates the sample returns `data_failure` and no contracts. A naive cutoff is an error.

### Evidence and timing

* Selection reuses the equity evidence checks. Exactly one current US `daily_history` must join independently enumerated price coverage to an active domestic common stock, a complete listing directory, matching issuer and issue metadata, a unique composite FIGI, listing MIC, USD currency, a verified split basis and the official unadjusted close. The market capture has a 36-hour limit. Only unambiguous alphabetic roots up to six characters qualify. Canadian listings lack this corroborated history.
* Use the XNYS regular calendar on an open US date, including holidays, daylight saving and short days. The latest completed close governs quotes and the underlying. At the next close the older sample stops qualifying. A weekend can separate sessions. The option record pins the exact market snapshot SHA-256 and timestamp. Refreshing the market requires a new option observation even if the ticker is unchanged.
* The provider's `updated` field supplies each `quote_at` and must equal the calendar close. The actual local receipt time is `observed_at` on the snapshot and each contract. For imports, the original reported observation is separately preserved as `sources[0].source_observed_at`. The source receipt includes the URL and SHA-256 of the exact input. The earliest replay is the inclusive `snapshot_at` recorded after validation. A later import cannot backdate availability.
* On December 11, 2026, a private live test returned 64 prior-close contracts across four expirations. Their quote timestamp was December 10 at 21:00 UTC. The market snapshot was recorded December 11 at 13:22:02.496944 UTC, the option response arrived at 20:41:32.847765 UTC and the first successful replay cutoff was 20:41:32.859637 UTC. Replay one microsecond earlier withheld every contract. No quotes are stored in Git.

### Bounds

One [historical chain request](https://www.marketdata.app/docs/api/options/chain/) selects standard contracts with positive bids, up to eight strikes near the money for each expiration nearest 45, 90, 180 and 365 calendar days, both calls and puts. The four targets and 64-contract cap limit collection. They carry no strategy weight. The request uses only [selected columns](https://www.marketdata.app/docs/api/universal-parameters/columns/), accepts [HTTP 200 or 203](https://www.marketdata.app/docs/api/), and has a 4-second connect limit, 10-second transfer limit, 12-second process timeout and no retries or redirects. [Rate limits](https://www.marketdata.app/docs/api/rate-limiting/) apply. An existing valid capture for the same market observation is reused without a request.

Each input is at most 256 KiB. A single writer atomically publishes a read-only JSON file containing the exact UTF-8 source body and binding. Its UTC filename includes the SHA-256 of the whole record. Limit each file to 512 KiB and each archive to 256 captures or 32 MiB. At capacity, preserve prior files under their retention terms and choose another dedicated archive. A replay verifies both digests and revalidates the original data. It ignores captures later than the cutoff. Multiple captures since the bound market timestamp and through the cutoff, a corrupt record, mismatched listing or invalid contract withhold the entire sample. A future-dated archive entry blocks new writes.

## Licensed local JSON

The following shape uses a **synthetic fixture** and cannot match the production listing. Supply the exact five underlying fields from the corroborated issue. Use a public HTTPS attribution link without credentials, query or fragment. Never include credentials in the path. The source URL is never fetched. The importer cannot verify the operator's licensing or independently authenticate the export.

```json
{
  "schema_version": 1,
  "source_url": "https://quotes.example.org/options",
  "observed_at": "2026-12-10T21:05:00Z",
  "underlying": {
    "ticker": "DEMO", "country": "US", "mic": "XNAS",
    "composite_figi": "BBG000000007", "currency": "USD"
  },
  "contracts": [
    {
      "option_symbol": "DEMO270319C00052500",
      "right": "call", "expiry": "2027-03-19", "strike": "52.5",
      "bid": "2.30", "ask": "2.35", "multiplier": 100, "standard": true,
      "quote_at": "2026-12-10T15:59:59-05:00", "delta": "0.57"
    }
  ]
}
```

Use one complete sample of 1–256 distinct contracts. Unknown fields, duplicate keys and incremental updates are rejected. A quote must be in the final 60 seconds through the official close. The supplied observation time must fall between that close and local receipt. All times require an explicit offset and at most six fractional-second digits.

The compact OCC symbol must exactly encode the ticker, expiry date, call or put, and eight strike digits in thousandths. Expiry must be a later calendar date and a US session within the four-year validation window. [Standard US equity terms](https://www.theocc.com/clearance-and-settlement/clearing/equity-options-product-specifications) mean 100 underlying shares, American exercise and physical settlement. For the API, these terms follow from the standard-only filter and exact root. Imports must explicitly declare standard terms and integer multiplier 100. The listing MIC identifies the underlying's exchange.

Strike and USD bid and ask per share are positive plain decimal strings. Strikes use at most thousandths and quotes use cents. Bid cannot exceed ask. Optional `delta` is a signed decimal string in [0, 1] for calls or [−1, 0] for puts. An omitted or null delta stays null. Each normalized contract also carries the underlying fields, `source_id` and the local `observed_at`.
