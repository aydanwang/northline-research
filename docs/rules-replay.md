# Equity eligibility and historical replay

The live long-equity setup is in calibration. The reviewed sources describe an accumulation timing exercise, fundamental screening and business tracking, and a chart overlay for long-term trends. Both initial purchases and additions still need defined eligibility criteria.

## Evidence and open decisions

| Public source | Version and locator | Verified use |
| --- | --- | --- |
| [Accumulation timing](https://www.blossomsocial.com/posts/POST-1790079070198-vaObeVez_qoQV3QbaHcPIAvML) | September 22, 2026 repost of a lesson dated March 29, 2024. Chart exercise ¶5, ¶7 and retrospective ¶13, ¶17–18. | The exercise illustrates a rise through 30 out of oversold and a decline through 70 out of overbought. The retrospective refers to a modified RSI for accumulation. The calculation, chart interval and suitability for an initial entry remain open. |
| [Company screening context](https://www.blossomsocial.com/posts/POST-1795466815462-G8bWeRAb_qoQV3QbaHcPIAvML) | November 23, 2026 repost of a lesson dated July 4, 2024, with retrospective dated November 4, 2026. Opening recap of the reprinted lesson, ¶17. | The recap refers to lessons 17 and 28 for screening earnings and free cash flow growth. It supplies neither comparable reporting periods nor a passing magnitude. The surrounding options examples do not set equity eligibility. |
| [Business tracking and trend context](https://www.blossomsocial.com/posts/POST-1796837204611-YagVHTFU_qoQV3QbaHcPIAvML) | December 9, 2026 repost and retrospective of a lesson dated August 5, 2024. P037 opening recap ¶3 and chart exercise ¶8–11, ¶15. | P037 attributes candidate identification through fundamental analysis to P017 and tracking a business to P028. It recommends a 200-day double exponential moving average (DEMA) to read the long-term price trend, with Bollinger bands to interpret the price range. The 200-day setting applies to this chart overlay only. |

All three links redirected once to distinct canonical post URLs and returned HTTP 200 on December 11, 2026. The author-supplied original and retrospective dates identify sections within the reposts. Earlier versions have no independent capture in this lane. Supersession beyond these links is unverified.

[The rulebook](../data/rules/equity.json) preserves the neutral link, SHA-256 of the final URL (UTF-8), exact publication and local verification instants, and section summaries. Paragraph numbers count nonempty lines of the public page’s JSON-LD `DiscussionForumPosting.text`. The SHA-256 digest covers that decoded text encoded in UTF-8 before any newline normalization. The page provides no JSON-LD modification date. The repository retains summaries and hashes. Original attribution remains at each linked post.

The rulebook pairs each calibration question with its impact. Resolve the modified RSI specification and its validity window, which actions it governs, the earnings and cash flow definitions and periods, mandatory checks and vetoes, valuation, and the exit and holding period. A source clarification should cite the exact version and section. An owner-selected convention needs a separate dated decision and effective time. Record a changed public version as a new source record, with that version’s summaries and questions. Preserve earlier records for repeatable replay.

## Live interface

`northline.rules.rule_state(as_of: datetime)` returns a mapping containing `status`, `reasons` and `sources`. Each reason is plain text. Each source is a neutral public link. This version returns `calibration`. A source must have been both published and verified locally by the cutoff. Only the latest visible version of each source contributes questions. P037 has an empty question list because it corroborates how the tools are used. Its citation becomes available at verification without adding an eligibility condition. A morning before verification has no visible source versions, even if a repost already existed publicly.

`northline.rules.eligibility(as_of, action)` accepts `entry` or `add`. Its mapping also includes the action and `eligible: false`. `northline.replay.replay(as_of)` returns both decisions with the exact source-version fingerprints. All entry points require a timestamp with a UTC offset. Replay reads versioned local inputs and does no network or current-clock lookup. Use the same Git revision to reproduce an output.

Run the following from the checkout to reconstruct the eligibility gate for December 10 at 08:55 Eastern. At that cutoff no reviewed version had been captured, so both actions were blocked. A market-wide candidate count or investment return cannot be inferred from this replay.

```sh
python3 -m northline.replay --as-of 2026-12-10T08:55:00-05:00
```

## Synthetic acceptance cases

```sh
python3 -m northline.replay --as-of 2026-12-10T08:55:00-05:00 --synthetic tests/fixtures/rules/morning.json
python3 -m northline.replay --as-of 2026-12-10T08:58:00-05:00 --synthetic tests/fixtures/rules/morning.json
python3 -m unittest discover -s tests -p 'test_rules*.py'
```

At 08:55 the first fictional listing passes its entry checks. Its add lacks evidence of an existing position. The second listing moved into oversold and fails the directional exercise. At 08:56 the fixture publisher corrects the first listing’s earnings assessment. At 08:58 that correction becomes visible to the replay and blocks the first entry.

The fixture uses invented listing IDs, market evidence, review findings and expiry times. Identifiers and the requested action bind each record to its case. Names and tickers have no influence. A hypothetical add needs its own dated position review. The fixture explicitly assumes two consecutive comparable chart readings. It supplies their values directly and treats a touch at 30 as unresolved. Any live use of this exercise would still require a verified chart specification.

Each check cites its own record and locator. Two facts may come from different sections of a single filing. Reusing one citation across checks blocks the fixture result. Each record carries a period or bar end, its release time, the time it was recorded, and an exclusive expiry time. Replays admit records through the cutoff inclusively. Within each listing, check and origin, the most recent visible period wins. Within that period the most recently released visible revision wins. Tied opposing findings and disagreeing current origins are flagged. Missing, stale, opposing or unresolved evidence blocks a fixture qualification.

The synthetic command returns `kind: synthetic_replay` and labels each result `fixture_outcome`. These examples produce no live eligibility, paper sessions, forecasts, or measured performance. Live decisions require dated market records for an independently discovered listing and approved rules for the intended action.
