"""Synthetic screens only. Exercise the same paper gates for picks and alternatives."""

from copy import deepcopy
from decimal import Decimal
from itertools import permutations
import unittest

from northline.option_review import ReviewError, paper_review


ISSUE = dict(ticker="DEMO", currency="USD", mic="XNAS", composite_figi="BBG000000007")
EARLY = "2027-01-15"
LATE = "2027-06-18"
SETUPS = {
    "long_call": ("P033", "Buy", "call", "Rising channel", "120"),
    "long_put": ("P034", "Buy", "put", "Failed bounce", "80"),
    "cash_secured_put": ("P035", "Sell", "put", "Low-level consolidation", "105"),
    "covered_call": ("P036", "Sell", "call", "High-level consolidation", "101"),
}


def quote(right, strike, bid, ask, expiry=LATE):
    symbol = f"DEMO{expiry[2:].replace('-', '')}{right[0].upper()}{int(Decimal(strike) * 1000):08d}"
    return dict(ISSUE, standard=True, multiplier=100, option_symbol=symbol, right=right,
                strike=str(strike), bid=str(bid), ask=str(ask), expiry=expiry,
                quote_at="2026-12-10T21:00:00+00:00")


def case(key, *quotes):
    lesson, side, right, pattern, target = SETUPS[key]
    setup = dict(key=key, title=key.replace("_", " ").capitalize(), lesson=lesson,
                 side=side, right=right, patterns=[pattern], matches=True)
    vix = dict(close="18" if side == "Buy" else "22", observed_at="2026-12-11T12:00:00+00:00")
    screen = dict(day="2026-12-11", vix=vix, strategies=[setup], chain_id="snapshot",
                  underlying=dict(ISSUE, spot="100"), contracts=list(quotes))
    inputs = dict(chain_id="snapshot", vix_at=vix["observed_at"], strategy=key, pattern=pattern,
                  confirmed=True, exit="  Reassess on a range break. ", entry_fee="0.65",
                  loss_limit="11000", target=target, horizon=LATE if key == "covered_call" else EARLY)
    if key == "covered_call":
        inputs.update(shares="100", iv_falling=True)
    if key == "cash_secured_put":
        inputs.update(reserved_cash="10500.65")
    return screen, inputs


class PaperReviewTests(unittest.TestCase):
    def test_long_call_balances_debit_and_move_then_compares_same_strike_across_terms(self):
        rows = [quote("call", 95, 9, 10), quote("call", 100, "5.90", 6),
                quote("call", 105, 2, 3), quote("call", 100, 3, 4, EARLY)]
        screen, inputs = case("long_call", *rows)
        original = deepcopy((screen, inputs))
        pick = paper_review(screen, inputs)
        self.assertEqual(original, (screen, inputs))
        self.assertEqual(("100", LATE, "Buy to open", 1, "Debit", "6", "600.65", "600.65", "106.0065"),
                         tuple(pick[k] for k in ("strike", "expiry", "action", "quantity", "flow", "price",
                                                 "net", "max_loss", "breakeven")))
        self.assertEqual("Reassess on a range break.", pick["exit"])
        self.assertIn("1,399.35 USD", pick["reason"])
        self.assertIn("rise of 6.01%", pick["reason"])
        self.assertIn("spread 0.10", pick["reason"])
        self.assertIn("189 days", pick["reason"])
        self.assertIn("10,000.00 USD", pick["risk"])
        self.assertEqual([("105", LATE), ("95", LATE), ("100", EARLY)],
                         [(c["strike"], c["expiry"]) for c in pick["alternatives"]])
        for c in pick["alternatives"]:
            self.assertEqual(set(pick) - {"alternatives"}, set(c))
            self.assertIn("paper", c["reason"])
            self.assertIn("entry fee 0.65 USD", c["reason"])
        for order in permutations(rows):
            self.assertEqual(pick, paper_review(dict(screen, contracts=list(order)), inputs))

    def test_long_put_compares_downside_and_only_uses_affordable_expiries(self):
        screen, inputs = case("long_put", quote("put", 100, 4, 5), quote("put", 90, 1, 2),
                              quote("put", 105, 8, 9), quote("put", 100, 3, 4, EARLY))
        pick = paper_review(screen, inputs)
        self.assertEqual(("100", LATE, "5", "500.65", "94.9935"),
                         tuple(pick[k] for k in ("strike", "expiry", "price", "max_loss", "breakeven")))
        self.assertIn("drop of 5.01%", pick["reason"])
        self.assertIn("1,499.35 USD", pick["reason"])
        self.assertIn("delivering 100 shares", pick["risk"])
        pick = paper_review(screen, dict(inputs, loss_limit="400.65", target="92"))
        self.assertEqual((EARLY, []), (pick["expiry"], pick["alternatives"]))

    def test_long_terms_ties_and_inferior_or_inadmissible_strikes(self):
        screen, inputs = case(
            "long_call", quote("call", 100, 4, 5), quote("call", 105, 2, 3),
            quote("call", 106, 3, 4),  # higher debit and harder break-even than 105
            quote("call", 120, 1, 2), quote("put", 100, 1, 2),
            quote("call", 100, 1, 2, "2026-12-18"), quote("call", 100, 8, 9, "2027-09-17"),
        )
        pick = paper_review(screen, dict(inputs, loss_limit="500.65"))
        self.assertEqual("105", pick["strike"])  # two extremes tie, so prefer lower loss
        self.assertIn("Ties", pick["reason"])
        self.assertEqual(["100"], [c["strike"] for c in pick["alternatives"]])
        self.assertEqual(LATE, pick["alternatives"][0]["expiry"])

    def test_alternatives_preserve_strike_comparison_and_cap_at_three(self):
        rows = [quote("call", 100, 5, 6), quote("call", 95, 8, 9, EARLY),
                quote("call", 100, 4, 5, EARLY), quote("call", 105, 2, 3, EARLY),
                quote("call", 110, 1, 2, EARLY)]
        screen, inputs = case("long_call", *rows)
        pick = paper_review(screen, inputs)
        self.assertEqual(3, len({c["option_symbol"] for c in pick["alternatives"]}))
        self.assertEqual(3, len(pick["alternatives"]))
        self.assertEqual("100", pick["alternatives"][0]["strike"])
        self.assertIn("earlier", pick["alternatives"][0]["reason"])
        self.assertEqual(pick, paper_review(dict(screen, contracts=rows[::-1]), inputs))

    def test_targets_must_clear_fee_adjusted_break_even_and_point_the_right_way(self):
        for key, right, even, wrong, precise in (("long_call", "call", "105.0065", "99", "105.000001"),
                                                 ("long_put", "put", "94.9935", "101", "94.999999")):
            screen, inputs = case(key, quote(right, 100, 3, 5))
            for target in (even, wrong, "100"):
                with self.subTest(key=key, target=target), self.assertRaisesRegex(ReviewError, "target"):
                    paper_review(screen, dict(inputs, target=target))
            with self.assertRaisesRegex(ReviewError, "loss"):
                paper_review(screen, dict(inputs, loss_limit="500.6499"))
            pick = paper_review(screen, dict(inputs, entry_fee="0.0001", loss_limit="500.0001"))
            self.assertEqual("500.0001", pick["max_loss"])
            self.assertEqual(precise, pick["breakeven"])

    def test_inconsistent_or_incomplete_quotes_do_not_imply_free_intrinsic_value(self):
        for key, right, strike in (("long_call", "call", 90), ("long_put", "put", 110)):
            screen, inputs = case(key, quote(right, strike, 3, 4))
            with self.assertRaisesRegex(ReviewError, "consistent"):
                paper_review(screen, inputs)
            good = quote(right, 100, 5, 6)
            screen["contracts"].append(good)
            for changes in (dict(ask=None), dict(bid="NaN"), dict(strike="Infinity"), dict(option_symbol=None),
                            dict(quote_at=None), dict(quote_at=""), dict(ask="0"), dict()):
                bad = dict(screen["contracts"][0], **changes)
                pick = paper_review(dict(screen, contracts=[bad, good]), inputs)
                self.assertEqual(("100", []), (pick["strike"], pick["alternatives"]))
            for value in (None, "0", "NaN", "Infinity", "1e1000", False):
                with self.subTest(spot=value), self.assertRaisesRegex(ReviewError, "close"):
                    paper_review(dict(screen, underlying=dict(ISSUE, spot=value)), inputs)

    def test_cash_secured_put_uses_effective_discount_and_full_gross_cash_and_ceiling(self):
        screen, inputs = case("cash_secured_put", quote("put", 105, 7, 8),
                              quote("put", 105, 6, 7, EARLY), quote("put", 110, 13, 15))
        pick = paper_review(screen, dict(inputs, loss_limit="9800.65"))
        self.assertEqual(("105", LATE, "Sell to open", "Credit", "7", "699.35", "9,800.65", "98.0065"),
                         tuple(pick[k] for k in ("strike", "expiry", "action", "flow", "price", "net",
                                                 "max_loss", "breakeven")))
        self.assertIn("10,500.65 USD", pick["risk"])
        self.assertIn("10,500.00 USD", pick["risk"])
        self.assertEqual([], pick["alternatives"])
        self.assertEqual([EARLY], [c["expiry"] for c in paper_review(screen, inputs)["alternatives"]])
        for changes, message in ((dict(reserved_cash="10500.64"), "Reserve"), (dict(target="104.99"), "ceiling"),
                                 (dict(loss_limit="9800.64"), "loss"), (dict(reserved_cash=None), "reserved cash")):
            with self.subTest(changes=changes), self.assertRaisesRegex(ReviewError, message):
                paper_review(screen, dict(inputs, **changes))

    def test_cash_secured_put_balances_credit_and_acquisition_cost(self):
        screen, inputs = case("cash_secured_put", quote("put", 90, 1, 2), quote("put", 95, 3, 4),
                              quote("put", 100, 5, 6), quote("put", 105, 5, 6))
        pick = paper_review(screen, inputs)
        self.assertEqual("95", pick["strike"])
        self.assertEqual(["90", "100"], [c["strike"] for c in pick["alternatives"]])
        screen["contracts"] = [quote("put", 105, 5, 6)]
        for fee in ("0", "0.65"):  # equal to the close or above it
            with self.assertRaisesRegex(ReviewError, "below the close"):
                paper_review(screen, dict(inputs, entry_fee=fee))
        screen["contracts"] = [quote("put", 105, "5.01", 6)]
        self.assertIn("under 0.01% below", paper_review(screen, inputs)["reason"])

    def test_covered_call_shorter_quiet_window_income_and_sale_proceeds(self):
        screen, inputs = case("covered_call", quote("call", 100, 6, 7, EARLY),
                              quote("call", 101, 5, 6, EARLY), quote("call", 105, 3, 4, EARLY),
                              quote("call", 110, 1, 2, EARLY), quote("call", 105, 8, 9),
                              quote("call", 105, 9, 10, "2027-09-17"))
        pick = paper_review(screen, inputs)
        self.assertEqual((EARLY, "105", "3", "299.35", "9,700.65", "97.0065"),
                         tuple(pick[k] for k in ("expiry", "strike", "price", "net", "max_loss", "breakeven")))
        self.assertIn("107.9935", pick["reason"])
        self.assertIn("quiet", pick["reason"])
        self.assertIn("assignment", pick["risk"])
        self.assertEqual([("101", EARLY), ("110", EARLY), ("105", LATE)],
                         [(c["strike"], c["expiry"]) for c in pick["alternatives"]])
        pick = paper_review(screen, dict(inputs, horizon=EARLY, target="105", loss_limit="9700.65"))
        self.assertEqual(("105", []), (pick["strike"], pick["alternatives"]))
        with self.assertRaisesRegex(ReviewError, "loss"):
            paper_review(screen, dict(inputs, horizon=EARLY, target="105", loss_limit="9700.64"))

    def test_covered_call_requires_continuous_cover_iv_and_an_above_close_gross_sale(self):
        screen, inputs = case("covered_call", quote("call", 105, 5, 6))
        for shares in ("99", "100.0", "-100", 100, None, True):
            with self.subTest(shares=shares), self.assertRaisesRegex(ReviewError, "100 unencumbered shares"):
                paper_review(screen, dict(inputs, shares=shares))
        for iv in (False, None, 1, "yes"):
            with self.subTest(iv=iv), self.assertRaisesRegex(ReviewError, "implied volatility"):
                paper_review(screen, dict(inputs, iv_falling=iv))
        with self.assertRaisesRegex(ReviewError, "quiet"):
            paper_review(screen, dict(inputs, horizon=EARLY))
        with self.assertRaisesRegex(ReviewError, "minimum sale"):
            paper_review(screen, dict(inputs, target="106"))
        with self.assertRaisesRegex(ReviewError, "exceed the close"):
            paper_review(dict(screen, contracts=[quote("call", 100, 5, 6)]), dict(inputs, target="99"))

    def test_no_write_without_positive_net_credit_or_valid_loss(self):
        for key, right in (("cash_secured_put", "put"), ("covered_call", "call")):
            screen, inputs = case(key, quote(right, 105, 1, 2))
            with self.assertRaisesRegex(ReviewError, "credit"):
                paper_review(screen, dict(inputs, entry_fee="100"))
            for bid in (110, 105 if right == "put" else 100):
                with self.assertRaisesRegex(ReviewError, "loss"):
                    paper_review(dict(screen, contracts=[quote(right, 105, bid, 111)]), inputs)

    def test_required_request_data_is_strict_and_errors_do_not_echo_input(self):
        screen, inputs = case("long_call", quote("call", 100, 4, 5))
        for field in inputs:
            incomplete = inputs.copy()
            del incomplete[field]
            with self.subTest(missing=field), self.assertRaises(ReviewError):
                paper_review(screen, incomplete)
        for changes in (dict(contract="secret"), dict(chain_id="secret"), dict(vix_at="secret"),
                        dict(strategy="short_call"), dict(confirmed=1), dict(confirmed="true"),
                        dict(pattern="Failed bounce"), dict(exit="  "), dict(exit="secret\nnew"),
                        dict(exit="x" * 181), dict(entry_fee=False), dict(entry_fee="-1"),
                        dict(entry_fee="0.00001"), dict(loss_limit="0"), dict(loss_limit="Infinity"),
                        dict(target=120), dict(target="NaN"), dict(target="12e1"), dict(target="1,200"),
                        dict(horizon="20270201"), dict(horizon="2027-02-29"), dict(horizon="2026-12-11"),
                        dict(horizon="2027-07-01")):
            with self.subTest(changes=changes), self.assertRaises(ReviewError) as error:
                paper_review(screen, dict(inputs, **changes))
            self.assertNotIn("secret", str(error.exception))

    def test_reject_unknown_evidence_strategy_or_changed_listing(self):
        good = quote("call", 100, 4, 5)
        screen, inputs = case("long_call", good)
        setup, = screen["strategies"]
        for bad in (None, {}, dict(screen, day=None), dict(screen, underlying=None), dict(screen, vix=None),
                    dict(screen, contracts=[]), dict(screen, contracts=[good, good]), dict(screen, strategies=[]),
                    dict(screen, strategies=[setup, setup]), dict(screen, strategies=[dict(setup, matches=1)]),
                    dict(screen, strategies=[dict(setup, matches=None)]),
                    dict(screen, strategies=[dict(setup, matches=False)]),
                    dict(screen, strategies=[dict(setup, side="Sell")])):
            with self.subTest(screen=bad), self.assertRaises(ReviewError):
                paper_review(bad, inputs)
        for edits in (dict(ticker="OTHER"), dict(composite_figi="other"), dict(currency="CAD"), dict(mic="XNYS"),
                      dict(standard=1), dict(multiplier=10), dict(bid="0"), dict(ask="3"), dict(right="put"),
                      dict(expiry=screen["day"])):
            with self.subTest(edits=edits), self.assertRaises(ReviewError):
                paper_review(dict(screen, contracts=[dict(good, **edits)]), inputs)
