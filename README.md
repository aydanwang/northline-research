# Northline Research

A private research service for US and Canadian exchange-listed stocks and a limited US options sample. The daily equity email targets 9:00 a.m. America/New_York on mornings when either market opens. The local dashboard adds conditional paper options recommendations.

[End-to-end build prompt](BUILD-PROMPT.md) · [Project instructions](AGENTS.md)

## Run the scanner

Use Python 3.12 from the repository root. Install the regular-session calendars once.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

## Open the local dashboard

From the registered checkout, start the dashboard with the existing virtual environment.

```sh
.venv/bin/python -m northline.dashboard
```

Open [Northline on this Mac](http://127.0.0.1:8765). Stop the process with Control-C. It binds only to loopback. Keep the app and its downloads private. It has no brokerage connection, background schedule or send action.

* **Overview** charts verified split-adjusted closing prices. The chart periods use 5, 21, 63 or all available consecutive sessions. Price changes compare the first and last displayed closes. Highs and lows are closing prices. Search the directory with ⌘ K. Use Markets to check the venue and currency of each price.
* **Snapshots** are selected from the date button. Morning brief uses the 08:45 Eastern cutoff. Research includes observations up to the selected day's first in-scope regular close, exclusive. After the close it is labeled Archive. Check the dates on the stock and option quotes. The latest saved research day can be older than today.
* **Options** shows four possible setups. A VIX match only identifies strategies worth examining. Select a strike to compare dates. Choose **Find a paper trade** to compare all available terms using your own dated thesis, acceptable price, horizon, risk limit, fee, exit plan and any collateral. Review the reason, risks, alternatives and maximum loss, then save a local text plan if useful. The app never assumes a position, pattern or account balance. The plan represents a simulation and records no performance.
* **Sources** links the neutral lesson IDs to their public originals. [Trade examples and ranking conventions](docs/options-rationale.md) · [Dated options rulebook](docs/options-sources.md)

### Option data availability

The pilot tries to capture a [prior US VIX close](docs/volatility.md) when the US is open and there is time. The [free historical options feed](https://www.marketdata.app/docs/account/data-freshness/) releases the prior session at the next open plus one second, normally **09:30:01 Eastern**. For a missing sample, open today's research view after release and choose **Collect prior-close quotes** on Options. That action can request one chain tied to the verified US listing with a 15-minute cooldown. It cannot change the morning cutoff. The same collection is available from the command line.

```sh
.venv/bin/python -m northline.option_chain refresh
```

The default capture covers one verified US equity, up to 64 contracts and four expiry dates. Canadian option chains are unavailable. The [option archive guide](docs/option-data.md) covers authorized local imports, timing and retention. Without a timely import the morning brief can flag a volatility match but cannot include these later quotes. A recommendation requires the interactive paper review.

## 08:20 Eastern pilot collection

Run this command from the registered checkout for the desktop's 08:20 America/New_York job. It writes dated observations to the ignored local archive.

```sh
.venv/bin/python -m northline.market pilot --archive var/market
```

When either market has a regular session, the pilot collects both countries and checks the saved listings and prices against each country's latest completed session. Its JSON receipt gives country counts and actual write and verification times. A successful pilot finishes before 08:45 Eastern. Use the exit status and receipt to check readiness. The general-purpose `northline.market refresh` command remains available for other collection times. [Market data and collection limits](data/market/README.md)

A verified pilot establishes that both countries have usable inputs. The brief separately reports how much of each venue has price coverage.

Optional SEC filing observations have their own archive and collection command. [Filing observations](docs/filings.md)

### Render the brief

Once the cutoff has passed, render the UTF-8 brief. The command reads the archive offline. Activating the virtual environment also makes the command available as `python3 -m northline.scan`.

```sh
.venv/bin/python -m northline.scan \
  --as-of 2026-12-11T08:45:00-05:00 --output var/briefs/2026-12-11.txt
```

The timestamp must include its UTC offset. Use `--archive DIRECTORY` to replay another archive. The same code, calendar version, archive and cutoff reproduce the same bytes. A run before the first recorded observation produces a dated data-failure brief. A future cutoff or file error returns a nonzero exit code. A successfully written brief returns zero, including when its contents report a coverage failure.

The desktop passes `NORTHLINE_OPEN_MARKETS=US,Canada`, `US`, or `Canada`. Securities, filing facts and paper observations use the intersection of this list and the regular sessions open on the Eastern date. The brief labels calendar closures. If the desktop omits a country whose calendar shows a session, the brief labels that exclusion separately. The standalone command checks both markets when the variable is absent. Keep the same scope when replaying a report.

## Read the brief

The coverage line describes the market data available at the cutoff. **PARTIAL** identifies incomplete venue or price coverage. **DATA FAILURE** means the scanner has no usable market observation at that cutoff. The strategy line reports **CALIBRATION** while required settings or decisions are unresolved. A healthy **NO MATCH** would require an active setup, complete in-scope evidence and completed evaluation of every eligible listing. The current rulebook keeps both initial entries and additions inactive.

US and Canadian calendar dates use Eastern time. Venue counts describe provider records. A price sample is selected in symbol order from records for the previous regular session on an open market. The brief names the currency, trading date, price basis and observation time. The sample is for coverage verification.

The owner approved one descriptive paper measure on December 11, 2026. **Paper observation | Standard 14-day RSI (Wilder)** uses the desktop-owned `paper.timing.wilder_rsi14` calculation. The scanner requires a verified common-equity identity and at least 15 consecutive completed daily closes on a verified split basis, ending on the latest completed regular session. It checks the exchange, issue identifier, currency and availability at the cutoff. The brief reports unavailable history by country when those inputs are absent. This observation has zero weight in either entry or add decisions. [Operator guideline](paper/guidelines.json) · [Open strategy questions](https://github.com/aydanwang/northline-research/issues/1)

Tests cover the July 1 Canadian holiday and the July 3 US holiday independently. US-dollar settlement holidays can affect Canadian settlement even when the Canadian exchange trades. [NYSE market calendar](https://www.nyse.com/markets/hours-calendars) · [TSX market calendar](https://www.tsx.com/en/trading/calendars-and-trading-hours/calendar)

## Evidence-only company analysis

The brief labels five verified teachings by their neutral reading-index IDs. P009 covers accumulation timing, P020 institutional holdings and entry research, P030 company screening, P048 earnings and price resistance, and E011 adding to an existing position. The dated rulebook retains the separate P037 trend reference. [Source evidence and calibration questions](docs/rules-replay.md)

The 08:20 pilot can also use a recent local SEC filing capture. The optional verified-market filing command selects from the independently priced US common-equity universe. The pilot requires a matching listing, issue identity, prior-session close and dated filing. Canadian issuer filings are outside the current sample. [Filing capture command and limits](docs/filings.md)

For a matched issuer the pilot gives a local semantic model up to two generic filing descriptions and the P030 and P048 teaching summaries. Its only output is a selection of supplied observation IDs for further reading. The report obtains the issuer, figures, units, periods, citations and calibration status directly from the archived inputs. P009 timing, P020 fund holdings and E011 additions require other kinds of evidence. [Local model and bounds](docs/evidence-model.md)

The pilot receipt's `evidence_analysis` field records whether a selection was archived or reused, the model abstained, evidence was missing, the archive was full, the time budget expired or the deterministic fallback was used. Market verification has its own status. Valid selections are saved under `var/analysis/` on this Mac, with a limit of 512 records. Retain this directory alongside the market and filing archives for replay. The report first exposes the frozen selections at 08:45 Eastern. A changed input, model failure or missing record leaves the dated facts and eligibility decision available in the deterministic brief. The report skips AI entirely when it lacks a matched issuer.

## Verify a change

```sh
.venv/bin/python -m unittest discover -s tests -v
```

The desktop program invokes the scanner with the same `--as-of` and `--output` arguments. Its runbook covers the owner-only delivery path. [Delivery runbook](ops/README.md)

The commissioning record gives the capture and report fingerprints, coverage counts and paper-session status. [Verification record](reports/README.md)
