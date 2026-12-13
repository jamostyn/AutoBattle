"""How odds and average damage are written, everywhere a fight's numbers are shown: the overlay, the
Game replay, Duos and the Battle tab, so one fight reads the same in each. Plain text, no window."""

DECIMALS = 2   # also what game records keep (live_odds)


def percent(count, total):
    """``count`` of ``total`` battles as a percentage with two decimals. "0%" and "100%" mean exactly
    none and exactly all; a share too small (or too near all) for two decimals says so."""
    if not count or not total:
        return "0%"
    if count == total:
        return "100%"
    share = 100 * count / total
    if share < 0.005:
        return "<0.01%"
    if share >= 99.995:
        return ">99.99%"
    return f"{share:.{DECIMALS}f}%"


def damage(total, wins):
    """Average damage over the battles won ("0" when there were none, or none did damage)."""
    if not total or not wins:
        return "0"
    average = total / wins
    return "<0.01" if average < 0.005 else f"{average:.{DECIMALS}f}"


def points(share, signed=False):
    """A difference between two shares, or a share's chance error (0.0163 -> "1.63"), in percentage points."""
    return f"{100 * share:{'+' if signed else ''}.{DECIMALS}f}"


def change(average):
    """An average amount with its sign, e.g. damage dealt less taken: "+7.26"."""
    return f"{average:+.{DECIMALS}f}"
