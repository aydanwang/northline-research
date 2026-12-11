"""Conditional one-contract comparisons from a verified option screen. No orders or fills.

paper_review(screen, inputs) uses the screen's Eastern ISO day, chain_id,
vix.observed_at, underlying (ticker, mic, composite_figi, currency, spot),
strategies (key, matches, title, lesson, side, right, patterns) and contracts
(listing identity, option_symbol, standard, multiplier, right, expiry, strike,
bid, ask, quote_at). The screen owns archive validation and the dated VIX test.

Request fields
    chain_id, vix_at   Exact snapshot ID and VIX observation timestamp displayed.
    strategy           long_call, long_put, cash_secured_put or covered_call.
    pattern            An observed pattern from that strategy's list.
    confirmed          True attests the setup, premium and obligations are acceptable.
                       For covered calls this includes an independently checked quiet
                       window through horizon and continuous share coverage.
    exit               One printable line of 1 to 180 characters about when to exit.
    entry_fee          Total opening fee, including an explicit zero if applicable.
    loss_limit         Positive maximum loss budget for one contract, including fee.
    target             Longs use a forecast at each compared expiry. Put writers
                       give a maximum gross purchase strike and call writers a
                       minimum gross sale strike, per share before any credit.
    horizon            Future YYYY-MM-DD. Minimum expiry, or for covered calls the
                       last quiet day before a catalyst. Both bounds are inclusive.
    reserved_cash      Put writers' available cash for the entire strike plus fee.
    shares             Call writers' unencumbered shares as a whole-number string.
    iv_falling         True confirms high and falling implied volatility for covered
                       calls separately from VIX. It is never inferred from quotes.
Amounts are unsigned decimal strings in the underlying currency, up to four
fractional digits. Confirmations are booleans. There is no manual selection.

The result (or each of up to three alternatives) identifies strategy, lesson,
pattern, exit, ticker, mic, currency, option_symbol, right, strike, expiry and
quote_at. It reports action, quantity, archived price per share, flow, net and
max_loss per contract, expiry breakeven per share, risk and reason. Only the
primary result has an alternatives list. Amounts are display strings. Only the
specified entry fee is modeled. Missing requirements raise ReviewError.

See docs/options-rationale.md for the lessons. The paper convention favors
the latest eligible expiry, except the earliest for covered calls. Within an
expiry, drop strikes that offer no more benefit for equal or greater loss.
Compare the gaps from minimum loss and maximum benefit, each divided by its
range among the remaining strikes. Minimize the larger gap. Ties favor less
loss, greater benefit, a narrower spread, then symbol order. Benefit means
gain at the forecast, credit for a put sale or total proceeds if called.
Show the extremes and compare the same strike across dates when available.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, localcontext
import re


class ReviewError(ValueError):
    """A safe explanation of a blocked paper comparison."""


_TERMS = {
    "long_call": ("Buy", "call"),
    "long_put": ("Buy", "put"),
    "cash_secured_put": ("Sell", "put"),
    "covered_call": ("Sell", "call"),
}
_SIZE = 100
_IDENTITY = ("ticker", "mic", "composite_figi", "currency")


def _amount(inputs, name):
    value = inputs.get(name)
    label = name.replace("_", " ")
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,4})?", value):
        raise ReviewError(f"Enter a valid decimal amount for {label}.")
    amount = Decimal(value)
    if not amount and name != "entry_fee":
        raise ReviewError(f"Enter a positive amount for {label}.")
    return amount


def _price(value):
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,16}(?:\.[0-9]{1,16})?", value):
        return Decimal(value)
    return None


def _day(value):
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    return None


def _number(amount, places=0):
    # Keep sub-cent fees and their effect on break-even visible.
    whole, _, fraction = f"{amount:,f}".partition(".")
    fraction = fraction.rstrip("0").ljust(places, "0")
    return whole + "." + fraction if fraction else whole


def _percent(difference, spot):
    value = difference * 100 / spot
    return "under 0.01%" if 0 < value < Decimal("0.01") else f"{value:.2f}%"


def _setup(screen, inputs):
    if isinstance(screen, dict) and screen.get("rationale_available") is False:
        raise ReviewError("Contract comparisons were not yet verified at this cutoff.")
    if (not isinstance(screen, dict) or not screen.get("contracts")
            or not isinstance(screen.get("underlying"), dict)):
        raise ReviewError("A matching archived option chain and underlying close are required.")
    if not isinstance(inputs, dict) or "contract" in inputs:
        raise ReviewError("Reload the paper review. Contracts are selected automatically.")
    vix = screen.get("vix")
    vix_at = vix.get("observed_at") if isinstance(vix, dict) else None
    if (not screen.get("chain_id") or inputs.get("chain_id") != screen["chain_id"]
            or not vix_at or inputs.get("vix_at") != vix_at):
        raise ReviewError("The quote or VIX evidence changed or is missing. Reload the review.")
    key = inputs.get("strategy")
    setups = [s for s in screen.get("strategies") or [] if isinstance(s, dict) and s.get("key") == key]
    if (len(setups) != 1 or setups[0].get("matches") is not True
            or not setups[0].get("title") or not setups[0].get("lesson")
            or _TERMS.get(key) != (setups[0].get("side"), setups[0].get("right"))):
        raise ReviewError("This strategy does not match the verified volatility guidance.")
    setup = setups[0]
    if inputs.get("pattern") not in (setup.get("patterns") or []) or inputs.get("confirmed") is not True:
        raise ReviewError("Confirm the observed pattern, premium and strategy requirements.")
    plan = inputs.get("exit")
    if not isinstance(plan, str) or not plan.isprintable() or not 1 <= len(plan.strip()) <= 180:
        raise ReviewError("Give a one-line plan for when to exit or reassess this paper trade.")
    if key == "covered_call":
        shares = inputs.get("shares")
        if not isinstance(shares, str) or not re.fullmatch(r"[0-9]{1,10}", shares) or int(shares) < _SIZE:
            raise ReviewError("Keep at least 100 unencumbered shares available throughout the contract.")
        if inputs.get("iv_falling") is not True:
            raise ReviewError("Separately confirm high and falling implied volatility.")
    return setup


@dataclass(frozen=True)
class _Choice:
    row: dict
    expiry: date
    strike: Decimal
    spread: Decimal
    net: Decimal
    loss: Decimal
    even: Decimal
    benefit: Decimal  # Gain at target, put credit or covered sale proceeds, across 100 shares.


def _priced(screen, setup, day, spot, target, fee):
    """Calculate expiry economics at one archived ask or bid per share."""
    key = setup["key"]
    issue = screen["underlying"]
    seen = set()
    for row in screen["contracts"]:
        if not isinstance(row, dict) or row.get("right") != setup["right"]:
            continue
        symbol = row.get("option_symbol")
        if not isinstance(symbol, str) or not symbol or not row.get("quote_at"):
            continue
        if symbol in seen:
            raise ReviewError("Duplicate contracts make the archived quotes ambiguous.")
        seen.add(symbol)
        if (row.get("standard") is not True or row.get("multiplier") != _SIZE
                or any(not issue.get(k) or row.get(k) != issue[k] for k in _IDENTITY)):
            continue
        expiry = _day(row.get("expiry"))
        if not expiry or expiry <= day:
            continue
        bid, ask, strike = (_price(row.get(k)) for k in ("bid", "ask", "strike"))
        if not (bid and ask and strike and bid <= ask):
            continue
        if setup["side"] == "Buy":
            sign = 1 if key == "long_call" else -1
            # A close and a near-close quote may disagree. Never imply free intrinsic value.
            if ask < sign * (spot - strike):
                continue
            net = loss = ask * _SIZE + fee
            even = strike + sign * net / _SIZE
            benefit = sign * (target - even) * _SIZE
        else:
            net = bid * _SIZE - fee
            if key == "cash_secured_put":
                loss = strike * _SIZE - net
                benefit = net
            else:
                loss = spot * _SIZE - net
                benefit = strike * _SIZE + net
            even = loss / _SIZE
        yield _Choice(row, expiry, strike, ask - bid, net, loss, even, benefit)


def _eligible(choices, key, inputs, horizon, spot, target, fee):
    limit = _amount(inputs, "loss_limit")
    if (key == "long_call" and target <= spot) or (key == "long_put" and target >= spot):
        raise ReviewError("The expiry target must be above the close for a call or below it for a put.")
    if not choices:
        raise ReviewError("No matching standard contract has a consistent two-sided quote at the close.")
    if key == "covered_call":
        choices = [c for c in choices if c.expiry <= horizon]
        if not choices:
            raise ReviewError("No call expires within the confirmed quiet window.")
    else:
        choices = [c for c in choices if c.expiry >= horizon]
        if not choices:
            raise ReviewError("No contract reaches your minimum expiry.")
    if key in ("long_call", "long_put"):
        choices = [c for c in choices if c.benefit > 0 and c.even > 0]
        if not choices:
            raise ReviewError("The expiry target must clear break-even after the ask and entry fee.")
    else:
        # An entry fee must not disguise a bid that covers the entire underlying exposure.
        choices = [c for c in choices if c.net > 0 and c.loss > fee]
        if not choices:
            raise ReviewError("No bid leaves a positive credit and valid loss exposure after the entry fee.")
        if key == "cash_secured_put":
            cash = _amount(inputs, "reserved_cash")
            choices = [c for c in choices if c.strike <= target and c.even < spot]
            if not choices:
                raise ReviewError("The gross strike must fit your ceiling and effective cost must be below the close.")
            choices = [c for c in choices if c.strike * _SIZE + fee <= cash]
            if not choices:
                raise ReviewError("Reserve cash for 100 shares at the full strike plus the entry fee.")
        else:
            choices = [c for c in choices if c.strike > spot and c.strike >= target]
            if not choices:
                raise ReviewError("The call strike must exceed the close and meet your minimum sale price.")
    choices = [c for c in choices if c.loss <= limit]
    if not choices:
        raise ReviewError("Maximum loss exceeds your limit for every otherwise eligible contract.")
    return choices


def _rank(group):
    """One expiry. Discard strikes offering no better benefit for equal or greater loss."""
    frontier = []
    for c in sorted(group, key=lambda c: (c.loss, -c.benefit, c.spread, c.row["option_symbol"])):
        if not frontier or c.benefit > frontier[-1].benefit:
            frontier.append(c)
    low, high = frontier[0], frontier[-1]

    def gap(c):
        # Minimize the worse proportional gap from the two best outcomes.
        # Multiply through by both ranges to avoid division and rounding ties.
        return max((c.loss - low.loss) * (high.benefit - low.benefit),
                   (high.benefit - c.benefit) * (high.loss - low.loss))

    # A stable sort keeps lower loss first when the gaps tie.
    return sorted(frontier, key=gap), low, high


def _select(choices, covered, benefit_name):
    groups = {}
    for c in choices:
        groups.setdefault(c.expiry, []).append(c)
    dates = sorted(groups, reverse=not covered)
    ranked, low, high = _rank(groups[dates[0]])
    pick = ranked[0]
    other = [_rank(groups[d])[0] for d in dates[1:]]
    alternatives = []

    def add(c, why):
        if c != pick and len(alternatives) < 3 and all(c != old for old, _ in alternatives):
            alternatives.append((c, why))

    add(low, "Lowest maximum loss at the same expiry.")
    add(high, f"Highest {benefit_name} at the same expiry.")
    for group in other:
        for c in group:
            if c.strike == pick.strike:
                difference = (c.expiry - pick.expiry).days
                timing = "later" if difference > 0 else "earlier"
                unit = "day" if abs(difference) == 1 else "days"
                add(c, f"Same strike expiring {abs(difference)} {unit} {timing}.")
    for group in other:
        add(group[0], "A different expiry under the same strike comparison.")
    for c in ranked:
        add(c, "Another tradeoff at the same expiry.")
    for group in other:
        for c in group[1:]:
            add(c, "Compare a different strike and expiry.")
    return pick, alternatives


def paper_review(screen, inputs):
    """Select once from the dated archive and apply identical gates to every alternative."""
    with localcontext() as context:
        context.prec = 72  # exact range products even with a high-precision underlying close
        return _review(screen, inputs)


def _review(screen, inputs):
    setup = _setup(screen, inputs)
    day, horizon = _day(screen.get("day")), _day(inputs.get("horizon"))
    if not day or not horizon or horizon <= day:
        raise ReviewError("Specify a future horizon in YYYY-MM-DD format for this dated review.")
    issue = screen["underlying"]
    spot = _price(issue.get("spot"))
    if not spot:
        raise ReviewError("A positive underlying close is required.")
    fee, target = _amount(inputs, "entry_fee"), _amount(inputs, "target")
    key = setup["key"]
    buying = setup["side"] == "Buy"
    covered = key == "covered_call"
    benefit_name = "gain at target" if buying else "proceeds if called" if covered else "net put credit"
    priced = list(_priced(screen, setup, day, spot, target, fee))
    choices = _eligible(priced, key, inputs, horizon, spot, target, fee)
    pick, alternatives = _select(choices, covered, benefit_name)

    def money(amount):
        return f"{_number(amount, 2)} {issue['currency']}"

    def display(c, why):
        row = c.row
        days = (c.expiry - day).days
        quote = "ask" if buying else "bid"
        unit = "day" if days == 1 else "days"
        terms = f"{days} {unit} to expiry. Archived {quote}, spread {_number(c.spread, 2)}, entry fee {money(fee)}."
        if buying:
            direction = "rise" if key == "long_call" else "drop"
            move = _percent(abs(c.even - spot), spot)
            economics = (f"Break-even needs a {direction} of {move} from {_number(spot)}. "
                         f"A finish at {_number(target)} would leave {money(c.benefit)} in gains.")
            exercise = (f"buying 100 shares for {money(c.strike * _SIZE)}" if key == "long_call"
                        else f"delivering 100 shares for {money(c.strike * _SIZE)}")
            risk = f"The entire debit can be lost. Close before expiry to avoid exercise, which requires {exercise}."
        elif covered:
            economics = (f"The strike clears the close by {_number(c.strike - spot)} and meets your "
                         f"{_number(target)} floor. Sale plus net credit would yield "
                         f"{_number(c.benefit / _SIZE)} per share if called.")
            risk = (f"Keep 100 unencumbered shares throughout. Early assignment can force sale for "
                    f"{money(c.strike * _SIZE)} and cap upside. Maximum loss assumes a fall from the close to zero.")
        else:
            economics = (f"The strike fits your {_number(target)} ceiling. Effective cost {_number(c.even)} "
                         f"is {_percent(spot - c.even, spot)} below the close after credit.")
            risk = (f"Reserve {money(c.strike * _SIZE + fee)} including the fee. Early assignment can require "
                    f"buying 100 shares for {money(c.strike * _SIZE)}. Maximum loss assumes a fall to zero.")
        return {
            "strategy": setup["title"], "lesson": setup["lesson"], "option_symbol": row["option_symbol"],
            "action": setup["side"] + " to open", "quantity": 1, "right": row["right"],
            "ticker": issue["ticker"], "mic": issue["mic"], "currency": issue["currency"],
            "strike": row["strike"], "expiry": row["expiry"], "quote_at": row["quote_at"],
            "price": row[quote], "flow": "Debit" if buying else "Credit", "net": _number(c.net, 2),
            "max_loss": _number(c.loss, 2), "breakeven": _number(c.even),
            "risk": risk, "exit": inputs["exit"].strip(), "pattern": inputs["pattern"],
            "reason": f"Conditional paper review only. {why} {economics} {terms}",
        }

    if covered:
        term = (f"Earliest eligible expiry limits the sale obligation to your quiet window through {horizon}. "
                "High and falling implied volatility is your observation.")
    elif buying:
        term = f"Latest eligible expiry gives the move more time and meets your {horizon} minimum."
    else:
        term = f"Latest eligible expiry meets your {horizon} minimum but commits the cash for longer."
    rule = (f"The paper rule minimizes the larger relative gap from lowest loss and highest {benefit_name}. "
            "Ties favor less loss, then greater benefit, narrower spread and symbol order.")
    if sum(c.expiry == pick.expiry for c in choices) == 1:
        rule = "Only one strike qualifies at this expiry."
    result = display(pick, f"{term} {rule}")
    result["alternatives"] = [display(c, why) for c, why in alternatives]
    return result
