"""Independent parking recommendation dimensions for the current search result."""
import math


def num(value):
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) and result >= 0 else None


def choices(results, predictions):
    """Return result indices; unavailable metrics never participate.

    Distance wins ties on other dimensions, then current row order. The
    dimensions remain independent, including when a facility has zero spaces.
    """
    rows = list(results.iterrows())
    distance = lambda row: num(row[1]["距離_m"])
    price = lambda row: num(row[1]["預估費用"])
    forecast = lambda row: num(predictions.get(row[0]))

    def select(metric, descending=False):
        eligible = [(i, row) for i, row in rows if metric((i, row)) is not None]
        if not eligible:
            return None
        return min(eligible, key=lambda pair: (
            (-1 if descending else 1) * metric(pair),
            distance(pair) if distance(pair) is not None else math.inf,
        ))[0]

    return {"nearest": select(distance), "most_spaces": select(forecast, True),
            "cheapest": select(price)}
