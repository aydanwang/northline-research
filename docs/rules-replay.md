# Equity eligibility and historical replay

The long-equity rules remain in calibration. P020 and P048 describe possible entries following institutional accumulation or sustained earnings through price weakness. E011 describes adding to a position opened on other evidence. Each action still needs defined eligibility criteria.

## Evidence and open decisions

| Public source | Version and locator | Verified use |
| --- | --- | --- |
| [P009, accumulation timing](https://www.blossomsocial.com/posts/POST-1790079070198-vaObeVez_qoQV3QbaHcPIAvML) | September 22, 2026 repost of a lesson dated March 29, 2024. Chart exercise ¶5, ¶7 and retrospective ¶13, ¶17–18. | The exercise illustrates a rise through 30 out of oversold and a decline through 70 out of overbought. The retrospective refers to a modified RSI for accumulation. The calculation, chart interval and suitability for an initial entry remain open. |
| [P020, institutional accumulation](https://www.blossomsocial.com/posts/POST-1792243372051-R8XV3fR6_qoQV3QbaHcPIAvML) | October 17, 2026 repost and retrospective of a lesson dated April 30, 2024. Reprinted lesson ¶4, ¶7–13 and retrospective ¶19, ¶25–28. | Compare a manager’s share counts over successive public Form 13F filings. A growing position is a lead. Entry timing also depends on fundamentals and a technical breakout. A continuing decline or an unresolved sideways range calls for waiting. |
| [P030, company screening](https://www.blossomsocial.com/posts/POST-1795466815462-G8bWeRAb_qoQV3QbaHcPIAvML) | November 23, 2026 repost of a lesson dated July 4, 2024, with retrospective dated November 4, 2026. Opening recap of the reprinted lesson, ¶17. | The recap refers to lessons 17 and 28 for screening earnings and free cash flow growth. It supplies neither comparable reporting periods nor a passing magnitude. The surrounding options examples do not set equity eligibility. |
| [P048, earnings and price resistance](https://www.blossomsocial.com/posts/POST-1731843982606-IqpLdRcE_qoQV3QbaHcPIAvML) | November 17, 2024 standalone post. Chart horizon ¶6, earnings and price ¶10, examples ¶15–17. | Earnings hold up while the share price falls or stays flat for an extended period. The entry examples wait for price to clear a previously tested ceiling. A company still trading inside the range remains under observation. |
| [E011, additions at price highs](https://www.blossomsocial.com/posts/POST-1750164212244-g8LV1de6_qoQV3QbaHcPIAvML) | June 17, 2025 standalone post. Restatement of P073 ¶1–2, position history ¶9, add application ¶14. | With a position already opened on separate evidence, the example considers adding when price reaches a new high or revisits a former peak. The reference period and price convention still require calibration. |
| [P037, supplemental business and trend context](https://www.blossomsocial.com/posts/POST-1796837204611-YagVHTFU_qoQV3QbaHcPIAvML) | December 9, 2026 repost and retrospective of a lesson dated August 5, 2024. P037 opening recap ¶3 and chart exercise ¶8–11, ¶15. | P037 attributes candidate identification through fundamental analysis to P017 and tracking a business to P028. It recommends a 200-day double exponential moving average (DEMA) to read the long-term price trend, with Bollinger bands to interpret the price range. The 200-day setting applies to this chart overlay only. |

All six links redirected once to distinct canonical post URLs and returned HTTP 200 on December 11, 2026. The author-supplied original and retrospective dates identify sections within the reposts. Earlier versions have no independent capture in this lane. Supersession beyond these links is unverified.

For P020, the active manager’s historical double-digit annualized return guides the choice of fund to research. Eight or more quarterly filings is the lesson’s suggested review history. Neither figure sets a stock acceptance threshold. For P048, the author prefers charts covering a year or more and describes patterns lasting months to years. How long a particular buildup must last, which earnings measure suffices and how to confirm a breakout remain open.

At a historical cutoff, P020 needs the actual public release of each comparable filing, the supporting company information and price evidence of the breakout. A quarter-end date alone cannot establish which holdings were public. P048 needs the earnings releases covering the buildup, the preceding price history that establishes resistance and the subsequent move above it. For either setup the service also needs to have recorded that evidence by the cutoff. A later filing, revision or price move can first inform a later assessment. The rule state describes what to look for and makes no listing-level finding.

[The rulebook](../data/rules/equity.json) preserves the neutral link, SHA-256 of the final URL (UTF-8), exact publication and local verification instants, and section summaries. Paragraph numbers count nonempty lines of the public page’s JSON-LD `DiscussionForumPosting.text`. The SHA-256 digest covers that decoded text encoded in UTF-8 before any newline normalization. The page provides no JSON-LD modification date. The repository retains summaries and hashes. Original attribution remains at each linked post.

The rulebook pairs each calibration question with its impact. Resolve the modified RSI specification and its validity window, which actions it governs, the earnings and cash flow definitions and periods, mandatory checks and vetoes, valuation, and the exit and holding period. A source clarification should cite the exact version and section. An owner-selected convention needs a separate dated decision and effective time. Record a changed public version as a new source record, with that version’s summaries and questions. Preserve earlier records for repeatable replay.

## Live interface

`northline.rules.rule_state(as_of)` returns `status`, `reasons` (open questions or calibration context) and `sources` (neutral public links, including supplemental P037 when available). The optional `entry_conditions` and `add_conditions` lists contain strings prefixed with the relevant source ID. Each describes one setup for its named action. The cutoff includes the latest version of each source that was both published and locally verified by that instant.

The first local verification of this entry-condition extraction was December 11, 2026 at 06:58:31.816492 UTC for P020 and 06:58:32.222987 UTC for P048. The commissioning replay at 06:45 UTC retains the earlier mapping without `entry_conditions`. The prior page inventory and its verification method are recorded in the [source audit](source-index.md).

At **2026-12-11T07:18:05.981373Z**, local verification of the E011 extraction completed the five-source set. From that inclusive instant, `teaching_sources` maps P009, P020, P030, P048 and E011 to original summary strings, and `teaching_urls` maps the same IDs to their neutral public permalinks. Earlier cutoffs omit both fields. Use `state.get("teaching_sources", {})` and `state.get("teaching_urls", {})` when rendering historical reports. The rulebook's `index_id` connects each lesson to the index while its stable `id` identifies versions across replays.

`northline.rules.eligibility(as_of, action)` accepts `entry` or `add`. Both return `calibration`, the action and `eligible: false`, along with open questions and dated links. An entry decision includes only its available `entry_conditions`. An add decision includes only its available `add_conditions`, starting with E011 at its verification instant. Its question about confirming price highs also applies only to additions. The five-source summary and URL maps belong to the full rule state. `northline.replay.replay(as_of)` returns both decisions with the exact source-version fingerprints. All entry points require a timestamp with a UTC offset. Replay reads versioned local inputs and does no network or current-clock lookup. Use the same Git revision to reproduce an output.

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
