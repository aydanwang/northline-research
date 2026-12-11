# Northline Research

A private premarket equity research service for US and Canadian exchange-listed stocks. The daily email targets 9:00 a.m. America/New_York on mornings when either market opens. Findings cite a verified teaching and timestamped market evidence. The service supports research and paper tracking.

[End-to-end build prompt](BUILD-PROMPT.md) · [Project instructions](AGENTS.md)

## Run the scanner

Use Python 3.12 from the repository root. Install the regular-session calendars once.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

### 08:20 Eastern pilot collection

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

## Verify a change

```sh
.venv/bin/python -m unittest discover -s tests -v
```

The desktop program invokes the scanner with the same `--as-of` and `--output` arguments. Its runbook covers the owner-only delivery path. [Delivery runbook](ops/README.md)

The commissioning record gives the capture and report fingerprints, coverage counts and paper-session status. [Verification record](reports/README.md)
