"""Independent parking recommendation dimensions for the current search result."""
import math

PREFERRED_SPACES = 4


def num(value):
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) and result >= 0 else None


def preferred(count):
    return count is not None and count >= PREFERRED_SPACES


def choices(results, predictions):
    """Return result indices; unavailable metrics never participate.

    Exclude full lots and unknown prices. Unknown forecasts still allow price and
    distance picks. Distance breaks ties, followed by current row order.
    """
    rows = [(i, row) for i, row in results.iterrows() if not row.get("僅月租", False)
            and num(row["預估費用"]) is not None and num(predictions.get(i)) != 0]
    distance = lambda row: num(row[1]["距離_m"])
    price = lambda row: num(row[1]["預估費用"])
    forecast = lambda row: num(predictions.get(row[0]))

    def select(metric, descending=False):
        eligible = [(i, row) for i, row in rows if metric((i, row)) is not None]
        if not eligible:
            return None
        return min(eligible, key=lambda pair: (
            not preferred(forecast(pair)),
            (-1 if descending else 1) * metric(pair),
            distance(pair) if distance(pair) is not None else math.inf,
        ))[0]

    return {"nearest": select(distance), "most_spaces": select(forecast, True),
            "cheapest": select(price)}


def pareto_front(results, predictions):
    """Find nondominated, potentially usable facilities on three objectives.

    Minimize distance and total parking cost; maximize predicted free spaces.
    Only compare complete records with a positive arrival estimate. Identical
    objective vectors are tied, not dominated. Return in increasing distance
    order for display, never as a weighted overall ranking.
    """
    candidates = []
    for index, row in results.iterrows():
        if row.get("僅月租", False):
            continue
        distance = num(row["距離_m"])
        price = num(row["預估費用"])
        available = num(predictions.get(index))
        if distance is None or price is None or available is None or available <= 0:
            continue
        candidates.append((index, (distance, price, -available)))

    def dominates(a, b):
        return all(x <= y for x, y in zip(a, b)) and any(x < y for x, y in zip(a, b))

    front = [(index, metrics) for index, metrics in candidates
             if not any(dominates(other, metrics) for _, other in candidates)]
    return [index for index, _ in sorted(front, key=lambda pair: pair[1][0])]


CRITERIA = ("步行距離", "停車費", "抵達空位")


def ranked_front(results, predictions, priority=()):
    """Rank the Pareto front by Manhattan TOPSIS. All three raw axes minimize."""
    order = tuple(CRITERIA.index(item) for item in priority) if priority else (0, 1, 2)
    if sorted(order) != [0, 1, 2]:
        raise ValueError("請將距離、費用和空位各排序一次")
    weights = [3 - order.index(j) if priority else 1 for j in range(3)]
    front = pareto_front(results, predictions)
    values = {i: (num(results.at[i, "距離_m"]), num(results.at[i, "預估費用"]),
                  -num(predictions[i])) for i in front}
    bounds = [(min(axis), max(axis)) for axis in zip(*values.values())]

    def sort_key(i):
        row = values[i]
        # Constant axes add zero to both distances.
        best = worst = 0.0
        for x, weight, (low, high) in zip(row, weights, bounds):
            if high > low:
                best += weight * ((x - low) / (high - low))
                worst += weight * ((high - x) / (high - low))
        score = worst / (best + worst) if best + worst else 1.0
        return (not preferred(-row[2]), -round(score, 12), *(row[j] for j in order), str(results.at[i, "CarParkID"]))

    return sorted(front, key=sort_key)


def parking_recommendations(results, predictions, priority=()):
    """Return map ranks and overlapping reasons without filtering map rows."""
    picks = choices(results, predictions)
    ranked = ranked_front(results, predictions, priority)[:3]
    ranks = {i: rank for rank, i in enumerate(ranked, 1)}
    reasons = {i: [f"綜合推薦第 {rank} 名"] for i, rank in ranks.items()}
    for key, title in (("nearest", "距離最近"), ("most_spaces", "抵達空位最多"), ("cheapest", "費用最低")):
        index = picks[key]
        if index is not None:
            if key != "most_spaces" and preferred(num(predictions.get(index))):
                title = f"{title}（預估 ≥ {PREFERRED_SPACES} 格）"
            reasons.setdefault(index, []).append(title)
    return ranks, reasons


def ev_choice(results, predictions):
    """Choose the closest station within the search results with a positive arrival forecast."""
    eligible = results[predictions.reindex(results.index).map(num).gt(0)]
    return eligible["距離_m"].idxmin() if not eligible.empty else None


def bike_choice(results, predictions, radius):
    """Choose the closest usable station, breaking distance ties by availability."""
    candidates = []
    for i, row in results.iterrows():
        if row.get("僅月租", False):
            continue
        distance = num(row["距離_m"])
        count = num(predictions.get(i))
        if not row["營運中"] or distance is None or distance > radius or not count:
            continue
        candidates.append((distance, -count, str(row["StationUID"]), i))
    return min(candidates)[-1] if candidates else None
