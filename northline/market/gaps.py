"""Market coverage facts and the archive-wide messages used by v1 readers."""


CANADIAN_HISTORY = (
    ("CA", "No Canadian split-verified daily history."),
    ("CA", "CSE prices for other-listed issues describe only trading on the CSE."),
)
DIRECTORIES = (
    (None, "The community equity directories can omit active issues and include stale mappings."),
    ("US", "US venues outside Nasdaq, NYSE, NYSE American, NYSE Arca and Cboe BZX are uncovered."),
)
PRICES = (
    ("US", "US prices cover the provider's public sample only."),
    ("CA", "CSE closes cover matched issues with confirmed trading and lack split adjustments."),
)
ARCHIVE_EVIDENCE = "Market archive contains no filing releases or live quotes."


def scoped_gap(message, country=None, exchange=None):
    return {"country": country, "exchange": exchange, "message": message}


class CoverageGaps:
    def __init__(self):
        self.messages = []
        self.scoped = []

    def add(self, message, country=None, exchange=None):
        self.messages.append(message)
        self.scoped.append(scoped_gap(message, country, exchange))

    def standing(self, facts):
        self.messages.append(" ".join(message for _, message in facts))
        self.scoped.extend(scoped_gap(message, country) for country, message in facts)


# Exact messages produced before captures carried structured provenance.
EARLY_CANADIAN_HISTORY = (CANADIAN_HISTORY[0], ("CA", "TSX, TSXV and Cboe Canada prices are uncovered."))
LEGACY_STANDING = {
    " ".join(message for _, message in facts): facts
    for facts in (CANADIAN_HISTORY, DIRECTORIES, PRICES, EARLY_CANADIAN_HISTORY)
}
COMMON_EVIDENCE = {ARCHIVE_EVIDENCE, "Live quotes and point-in-time issuer financial releases are unavailable."}


def legacy_scoped_gaps(snapshot):
    countries = {m["exchange"]: m["country"] for m in snapshot["markets"]}
    basis = {message: series["exchange"] for series in snapshot["daily_history"]
             for message in series["basis"]["gaps"]}
    gaps = CoverageGaps()
    for message in snapshot["gaps"]:
        mic, _, detail = message.partition(" ")
        if message in LEGACY_STANDING:
            gaps.standing(LEGACY_STANDING[message])
        elif mic in countries and detail.startswith(("directory ", "withheld ")):
            gaps.add(message, countries[mic], mic)
        elif message in basis:
            gaps.add(message, "US", basis[message])
        elif message.startswith("US public daily history unavailable ("):
            gaps.add(message, "US")
        elif message.startswith("CSEListed venue closes unavailable ("):
            gaps.add(message, "CA", "XCNQ")
        elif message.startswith(("CSEOther venue closes unavailable (", "CSE venue close unavailable (")):
            gaps.add(message, "CA")
        elif message in COMMON_EVIDENCE or message.startswith("Directory version unavailable ("):
            gaps.add(message)
        # Unrecognized legacy prose remains in the original archive-wide gaps.
    return gaps.scoped
