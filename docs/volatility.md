# Daily VIX observation

The private paper screen uses the daily `CLOSE` for the Cboe Volatility Index® (VIX®). Cboe links its [daily CSV](https://cdn-api.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv) from the [historical data page](https://www.cboe.com/tradable_products/vix/vix_historical_data). The collector reads only that file. It never requests a quote page or an options chain.

Keep this use personal, noncommercial and local. [Cboe’s website terms](https://www.cboe.com/terms) describe the personal download allowance in section 2 and information limits in section 4. The collector discards the history after extracting one close and its provenance. Keep observations outside Git and shared reports. Review [Cboe’s content permissions](https://www.cboe.com/use-of-content) before any broader use.

## Capture

Call `northline.volatility.refresh(archive, publish_before=cutoff)` with a dedicated private directory such as `Path("var/volatility")`. The optional cutoff must be a timezone-aware datetime. A successful call returns the path to a read-only JSON receipt. Use the existing receipt for replay.

The collector uses the latest completed XNYS session at the start of the attempt. It accepts that date starting 15 minutes after the equity close, including on shortened sessions. This collection rule accounts for the regular 4:15 p.m. Eastern end of VIX calculation described in [Cboe’s methodology, section 4](https://cdn.cboe.com/resources/indices/Volatility_Index_Methodology_Cboe_Volatility_Index.pdf). An early attempt fails immediately. The target row must occur exactly once and have positive decimal values with both open and close inside the daily range.

One call allows one HTTPS GET through the market downloader with system curl 8.4 or later. The limits are 5 seconds to connect, 10 seconds for the request, a 12-second process timeout, 1 MiB and 20,000 data rows. There are no retries or redirects. A denial, missing row, invalid response, competing writer, clock reversal or publication failure raises an exception and supplies no new observation.

Publication must finish strictly before both the supplied deadline and the next regular US equity close. A single writer stages the receipt, syncs it and publishes by atomic hard link under the market archive lock. A late link rolls back. Replay ignores interrupted writes identified by their pending markers. Keep the directory intact, including hidden files. Each receipt is limited to 1 KiB. At 512 entries excluding the writer lock, preserve this directory for earlier cutoffs and start a new archive.

## Offline replay

```python
from datetime import datetime
from pathlib import Path
from northline.volatility import load_vix

cutoff = datetime.fromisoformat("2026-12-11T15:45:00-05:00")
observation = load_vix(cutoff, Path("var/volatility"), "2026-12-10")
```

Supply an aware cutoff and the exact completed US session in `YYYY-MM-DD` form. The caller chooses the session for its screen. The reader returns the latest valid receipt observed by the cutoff, inclusively, capped at the current UTC time. It skips corrupt, out-of-window and future observations. Equal-time conflicts, missing evidence and unreadable archives return `None`. There is no substitution from another date.

| Field | Meaning |
| --- | --- |
| `session_date` | US trading date from the daily file |
| `close` | VIX index level as a decimal string, preserving source precision |
| `observed_at` | UTC ISO timestamp after the local download and validation |
| `url` | Published CSV URL |
| `sha256` | SHA-256 of the full downloaded bytes |

The filename separately binds the session, observation time and SHA-256 of the receipt bytes. A later correction has its own timestamp and cannot enter an earlier replay. The source fingerprint lets the owner compare an independently retained authorized file. The local receipt alone cannot reconstruct the original CSV.

Run the offline tests with `.venv/bin/python -m unittest tests.test_volatility -v`.
