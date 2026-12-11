# Public source audit

Checked 2026-12-11 UTC against the [reading inventory](../references/reading-index.json). Its 114 IDs and locators matched the supplied routing list. Series 1 has 102 entries (`P`), series 2 has 12 (`E`), and lettered items retain their own IDs. The inventory also supplies five direct permalinks in `verified_public_pages` for P009, P020, P030, P048 and E011. All five are included in the 12 independently verified pages below.

## Where the index links go

| Desktop result | Entries | Evidence |
| --- | ---: | --- |
| Redirect to app listing | 112 | Every populated locator returned HTTP 301. After deduplication, all 109 requests pointed to the same Apple listing. Following that destination once returned HTTP 200. [Final destination](https://apps.apple.com/ca/app/blossom-social-investing/id1592237485) |
| Missing locator | 2 | E002 and E009 have empty URL fields. |
| Shared locator | 3 pairs within the 112 | P006 / P007, P063 / P064, and P044 / E003. Each pair shares the exact input URL. The intended post for each side remains unconfirmed. |

The desktop redirect exposed no lesson text. For P059, an Android browser signature also led to an app listing. These observations leave installed-app behavior unknown. All 12 pages below were reached independently by public post ID and matched by publisher byline, series, item number and subject.

**102 entries still lack a verified first-party page** (100 populated locators and two empty). In inventory order, including lettered entries within each range, these are P001–P008, P010–P010A, P012, P014–P019, P021–P029, P031–P033A, P034A, P035A, P036A, P038–P047, P049–P088, P090 and E001–E010. Other lessons discuss P017, P028 and P073, so those references are identified separately below.

## Public pages and versions

The first date is the original publication date stated by the author, or the publisher's UTC post date for a standalone post. The second is the publisher's UTC post date for the republication. A dated retrospective belongs to the later version. Each ID-based permalink resolves to the publisher's attributed post, including when the site redirects it to a titled URL.

| ID and public page | Original | Republication | Section to consult and what it establishes |
| --- | --- | --- | --- |
| [P009](https://www.blossomsocial.com/posts/POST-1790079070198-vaObeVez_qoQV3QbaHcPIAvML) | 2024-03-29 | 2026-09-22 | The two-point exercise puts potential buy timing at an upward crossing of 30 and sell timing at a downward crossing of 70. The retrospective stresses leaving the zone and describes using modified RSI for accumulation. |
| [P011](https://www.blossomsocial.com/posts/POST-1790340454216-4wRQuPTd_qoQV3QbaHcPIAvML) | 2024-04-05 | 2026-09-25 | The discussion of sideways prices gives two possible explanations, institutional accumulation and distribution. A flat chart alone leaves their direction unresolved. |
| [P013](https://www.blossomsocial.com/posts/POST-1790783822458-RrpxAoQK_qoQV3QbaHcPIAvML) | 2024-04-08 | 2026-09-30 | The closing recommendation pairs a macroeconomic information source with evidence of buying and selling in prices. |
| [P020](https://www.blossomsocial.com/posts/POST-1792243372051-R8XV3fR6_qoQV3QbaHcPIAvML) | 2024-04-30 | 2026-10-17 | In the quarterly filing exercise, the reader compares successive Form 13F holdings disclosures to spot accumulation, then looks for a technical breakout alongside fundamentals. A historical reading can use a filing only after publication. |
| [P030](https://www.blossomsocial.com/posts/POST-1795466815462-G8bWeRAb_qoQV3QbaHcPIAvML) | 2024-07-04 | 2026-11-23 | The recap at the start of the reproduced lesson ties P017 and P028 to an initial fundamental screen focused on rising earnings and free cash flow. Later sections address options. |
| [P034](https://www.blossomsocial.com/posts/POST-1796306200792-Q7ByLrrV_qoQV3QbaHcPIAvML) | 2024-07-18 | 2026-12-03 | The put-purchase section explains paying a premium for a right to sell. Its conditions apply to an option position. |
| [P035](https://www.blossomsocial.com/posts/POST-1796477850819-YOCCaNS6_qoQV3QbaHcPIAvML) | 2024-07-20 | 2026-12-05 | The put-sale section describes the obligation to purchase shares on assignment. |
| [P036](https://www.blossomsocial.com/posts/POST-1796730333222-6MRYcULJ_qoQV3QbaHcPIAvML) | 2024-07-22 | 2026-12-08 | The covered-call section assumes the seller already owns the underlying shares. |
| [P037](https://www.blossomsocial.com/posts/POST-1796837204611-YagVHTFU_qoQV3QbaHcPIAvML) | 2024-08-05 | 2026-12-09 | The opening assigns candidate identification to P017 and business tracking to P028. The chart setup recommends a 200-day double exponential moving average for long-term trend and adds Bollinger bands. |
| [P048](https://www.blossomsocial.com/posts/POST-1731843982606-IqpLdRcE_qoQV3QbaHcPIAvML) | 2024-11-17 | — | The setup contrasts continuing earnings with a prolonged flat or falling share price. The chart discussion distinguishes the buildup from a later break above resistance. |
| [P089](https://www.blossomsocial.com/posts/POST-1767396386148-wIQVxqzP_qoQV3QbaHcPIAvML) | 2026-01-02 | — | The cycle discussion interprets geopolitical and money-flow developments as of the post date. |
| [E011](https://www.blossomsocial.com/posts/POST-1750164212244-g8LV1de6_qoQV3QbaHcPIAvML) | 2025-06-17 | — | The opening restates P073 on new highs and former peaks. The concluding application adds to existing positions originally opened using other tools. |

The nine republications identify earlier publication dates and add commentary. P009 reaffirms the original crossing direction. E011 explicitly restates part of P073. None of the reviewed pages declares an indexed lesson withdrawn or replaced. The older publication date alone cannot establish when later commentary became available.

## Unresolved eligibility evidence

| Question | What can be used | What remains open |
| --- | --- | --- |
| How is RSI calculated? | P009 supplies the two crossing directions. Its accompanying graphic has no chart settings. | The price input, lookback, smoothing or modification, bar interval and close-confirmation convention are unspecified. P037's 200-day setting applies to its trend overlay. P059's indexed sell lesson could not be verified. |
| Initial purchase or addition? | P009 discusses entry timing and accumulation. E011 explicitly applies its price-level signal to an addition. P048 gives a breakout example following a prolonged setup. | These passages supply no general test for opening a new position on an RSI crossing or a new high. The RSI and breakout examples have different prerequisites. |
| What passes the fundamental screen? | P030 identifies rising earnings and free cash flow as areas to examine. P037 places that work at candidate identification and distinguishes subsequent business monitoring. | The public P017 or P028 lesson text, financial definitions, comparison periods, thresholds, exceptions and sufficient acceptance conditions remain unverified. |

## Maintaining the audit

1. Run `python3 data/sources/check_routes.py` from the repository root with `curl` on the path. It reads the existing inventory, emits one CSV row per ID and requests each distinct share URL at most once. It uses serial GETs, a one-second pause between requests, an eight-second timeout, a 512 KiB cap, and a 120-request ceiling. It discards response bodies. The probe stops on a transfer error, HTTP 403, HTTP 429, or a server error. Resolve any `unattempted` or `inspect_*` rows in a later review.
2. Compare counts and duplicate pairs with the previous dated observation. Inspect unfamiliar destinations once. A store page, sign-in prompt or mention in another post leaves the original unresolved. Record a missing or shared locator under every affected ID until a publisher page identifies the item.
3. Use public search and the publisher's post sitemap to find candidates. Open each post signed out. Confirm the publisher, series, item number, topic and relevant section. Record a working ID-based link, original date, version date and a short summary. Preserve attribution at the destination. Keep reader comments, example securities and holdings out of the evidence.
4. Record an explicit correction or replacement alongside the earlier reading, with its own publication date. Keep historical replays tied to the evidence available at their cutoff. Flag any change to screening or timing for calibration review.
