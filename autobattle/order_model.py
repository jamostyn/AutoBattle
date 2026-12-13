"""What an order's result is likely to be, judged from all the orders like it.

A few battles say little about one order, but thousands of orders share the same pieces: which minion
stands where, and which stands right of which. This fits one number to every such piece (weighted least
squares) and adds them up. The order search (order_search.py) mixes that forecast with each order's own
battles, so luck in a handful of battles does not decide which orders are dropped. Plain numbers in and
out: no battles, no window, standard library only.
"""

RIDGE = 1e-3   # a trace of pull towards 0, so pieces the data can't tell apart still get an answer


def piece_count(kinds, places):
    """How many numbers `fit` works out."""
    return 1 + kinds * places + kinds * kinds


def _pieces(order, kinds):
    """The numbers that apply to this order: the base, each minion's place, each neighbour pair."""
    places = len(order)
    neighbours = 1 + kinds * places
    return [0, *(1 + kind * places + place for place, kind in enumerate(order)),
            *(neighbours + left * kinds + right for left, right in zip(order, order[1:]))]


def fit(rows, kinds):
    """rows: (order, average, weight) triples; an order is the minions' kind numbers (below `kinds`), left
    to right, and a weight says how sure its average is (1 / its variance). Returns a function: order -> forecast."""
    size = piece_count(kinds, len(rows[0][0]))
    table = [[0.0] * (size + 1) for _ in range(size)]   # the last column is the right-hand side
    heaviest = max(weight for _, _, weight in rows)     # so RIDGE means the same whatever the weights
    for order, average, weight in rows:
        pieces, weight = _pieces(order, kinds), weight / heaviest
        for one in pieces:
            line = table[one]
            for other in pieces:
                line[other] += weight
            line[size] += weight * average
    for one in range(size):
        table[one][one] += RIDGE
    numbers = _solve(table)
    return lambda order: sum(numbers[one] for one in _pieces(order, kinds))


def _solve(table):
    """Gaussian elimination. The table is symmetric and, with RIDGE, never has a 0 where it divides."""
    size = len(table)
    for step, pivot in enumerate(table):
        for line in table[step + 1:]:
            share = line[step] / pivot[step]
            if share:
                for column in range(step, size + 1):
                    line[column] -= share * pivot[column]
    numbers = [0.0] * size
    for row in reversed(range(size)):
        line = table[row]
        numbers[row] = (line[size] - sum(line[c] * numbers[c] for c in range(row + 1, size))) / line[row]
    return numbers
