# Research verification

## Options and dashboard replay · December 11, 2026

The 08:45 Eastern replay predates the option lessons and quote capture. The later 15:49 research view can join one independently identified US listing with 64 historical contracts across four expiries. Two strategies met only the VIX preference. No trade was inferred from that observation. A browser test with hypothetical inputs exercised the comparison and blocked a second attempt with insufficient collateral. Neither scenario counts as a position, fill or completed trade.

| Local evidence | SHA-256 |
| --- | --- |
| Market snapshot bound to the chain | `70bd549f58f27b03f42024fc85f594e8a9f4d38a2210afcd9da941fb56833a69` |
| Volatility receipt | `9f30eb6a34a63c0db8001fa58d52654c7b4a97d24d5c578d18ea363714ddbfa0` |
| Historical option archive | `91a36e65bd7a1c7f45f1d3fb4e8f12cb531cae4a7221a941eb152f730749127e` |
| 08:45 brief with both markets | `76125500892acb26db339a87e48a06eb8ab78d98c9805461e1ef5efbf8c8b7c9` |
| 15:49 brief with both markets | `6eeb4ba60b869724cafeef1e5b537416bdc1b1eac8c5736f9bcca1bcddff3996` |

Use the [scanner command](../README.md#render-the-brief) with `2026-12-11T15:49:00-05:00` and the registered private archives. Keep quotes and exported plans local. [Observation timing](../docs/option-data.md) · [Paper conventions](../docs/options-rationale.md)

## Desktop commissioning at 01:38 Eastern

The desktop retained its original UTF-8 brief at `.local/commissioning-brief.txt` in the registered checkout. Its December 11, 2026 cutoff was `2026-12-11T06:38:06.167194+00:00`. It reported **PARTIAL** coverage and **CALIBRATION**, with one US close and 355 Canadian closes. The single USD paper observation was a standard 14-day Wilder RSI of **42.80**. The brief marked Canadian history unavailable.

| Local artifact | SHA-256 |
| --- | --- |
| Desktop commissioning brief | `e3ff202ac427c5a0bb1739b945acd62a90e755b8ac85906ba003dafa0bd6e5b1` |
| Compressed market capture at 06:37:07.621779 UTC | `0f4b571a3230fdfe126182514164ad4f37983c85ccc17afde731ee69ca8d9209` |

The desktop-owned calculation reproduces 42.80 from the 71 stored US closes through December 10. The per-venue directory file receipts record the revision. The separate directory reference receipt lacks its required `version` field. The early archive also lacks the provider’s original issue metadata and corporate-action rows used to validate the daily history. Replaying the 01:38 cutoff on published code therefore yields **DATA FAILURE**. The original brief and capture remain local. A later capture supplied the provenance needed for the replay below. [Price-history coverage work](https://github.com/aydanwang/northline-research/issues/2)

## Reproducible commissioning brief at 01:45 Eastern

The December 11, 2026 brief freezes the inputs at 01:45 Eastern, before the scheduled 08:45 cutoff. The local UTF-8 file is `var/briefs/commissioning-2026-12-11.txt`. The 09:00 delivery and its receipt belong to the desktop program.

| Coverage in the commissioning capture | Result |
| --- | ---: |
| US venue directories / listing records | 5 / 6,732 |
| Canadian venue directories / listing records | 4 / 3,531 |
| Prior-session closes, US / Canada | 1 / 857 |
| Verified common equities with sufficient split-consistent history, US / Canada | 1 / 0 |
| Live SEC filing facts | 0 |
| Completed paper trading sessions / target | 0 / 20 |

Of the 857 Canadian records, 355 are CSE-listed issues and 502 are listed elsewhere and traded on the CSE. Each sampled close identifies its trading venue. The reported Wilder value uses 71 US daily closes. Initial entries and additions are in calibration. Holding-period returns are unavailable. The fictional replay cases contribute zero paper sessions.

The 01:45 brief uses the capture with compressed SHA-256 `d50beaeea74e2d05dd60fd744d248ee5aefd1b09773760b48e547cc336148c5a` in `var/market`. The ignored `var/filings` archive records the SEC HTTP 403 responses. With both archives, the following command reproduces the brief. Its SHA-256 is `093e88e1ae9438cca2b3bbf9afd33b3e39c2b15ef37f826c0c274972e0782d53`.

```sh
NORTHLINE_OPEN_MARKETS=US,Canada .venv/bin/python -m northline.scan \
  --as-of 2026-12-11T01:45:00-05:00 --output var/commissioning-replay.txt
shasum -a 256 var/commissioning-replay.txt
```

The 114-entry reading inventory has 12 independently verified public originals. All 109 distinct populated short links redirected to an app-store listing on the desktop check. The source audit records the missing items, duplicate links and confirmed public versions. [Source audit](../docs/source-index.md)

The desktop lead can track the modified indicator, first-entry prerequisites, company-screen comparisons and exit questions in the private issue. [Strategy decisions](https://github.com/aydanwang/northline-research/issues/1)

## Pre-cutoff pilot verification

On December 11, 2026, the manual pilot wrote a fresh capture at 02:10:20.411 Eastern and verified the saved archive at 02:10:20.426. The cutoff was 08:45 Eastern. The registered checkout retains the JSON receipt at `var/receipts/pilot-20261211T071020Z.json`. Its market snapshot SHA-256 is `4c0ea482120dc6232b99f0c2d1d3b7f863d64527122822961d3a720ed2829867`.

| Country | Listing records | Matched closing prices for December 10 |
| --- | ---: | ---: |
| US | 6,732 | 1 |
| Canada | 3,531 | 857 |

The corresponding brief at `var/briefs/pilot-20261211T071021Z.txt` used a 02:10:21 Eastern cutoff. It reports partial price coverage, the two dated entry conditions and strategy calibration. The desktop lead owns the separate 08:20 collection job.

## Evidence analysis verification

The December 11 pilot completed at 02:28:55.822334 Eastern and saved `var/receipts/evidence-pilot-20261211T072855Z.json` in the registered checkout. The capture had 1 US and 857 Canadian prior-session prices across 10,263 listing records. Its SHA-256 is `7391a976cec0194bcbc54dd429b3a42eb92f63f5afa04a4abbe26ccee3454409`. The optional SEC archive supplied zero filing facts. The pilot recorded `no_evidence` and the brief retained **PARTIAL** coverage and **CALIBRATION**. The brief names all five verified teaching IDs, including E011 for additions.

To reproduce the filed brief with the same UTC cutoff and market scope, run from the registered checkout.

```sh
NORTHLINE_OPEN_MARKETS=US,Canada .venv/bin/python -m northline.scan \
  --as-of 2026-12-11T07:28:55.822334+00:00 --output var/evidence-replay.txt
shasum -a 256 var/evidence-replay.txt
```

The brief SHA-256 is `8cf2dd6116fb40cbb3bc895508bdf382a6036ea67d020da29a419f232e64049d`. A separate on-device model check used only the two generic accounting descriptions. With the production descriptions, both P030 and P048 retained a reference to the earnings observation. The collector withholds P020 until it has institutional holdings evidence. A synthetic matched-issuer test exercised the pilot and offline scanner from end to end. These checks contribute zero live candidate evaluations or paper sessions. [Model verification](../docs/evidence-model.md)
