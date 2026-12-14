"""Look up the two independent weekly YouBike MLP exports in Taiwan time."""
import gzip
import json
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

CODES = {"Taichung": "TXG", "Kaohsiung": "KHH"}
DATA = Path(__file__).resolve().parent / "data"


@lru_cache(maxsize=2)
def _load(code, version):
    with gzip.open(DATA / f"youbike_{code}.json.gz", "rt", encoding="utf-8") as f:
        table = json.load(f)
    if not isinstance(table, dict) or not table:
        raise ValueError("Empty station table")
    for uid, (capacity, counts) in table.items():
        if (not uid.startswith(code) or not isinstance(capacity, int) or capacity <= 0
                or len(counts) != 2016
                or any(not isinstance(n, int) or not 0 <= n <= capacity for n in counts)):
            raise ValueError(f"Invalid weekly predictions for {uid}")
    return table


def forecast(city, uid, arrival):
    code = CODES[city]
    path = DATA / f"youbike_{code}.json.gz"
    info = _load(code, path.stat().st_mtime_ns).get(uid)
    if info is None:
        return None
    if arrival.tzinfo is not None:
        arrival = arrival.astimezone(ZoneInfo("Asia/Taipei"))
    slot = arrival.weekday() * 288 + arrival.hour * 12 + arrival.minute // 5
    capacity, counts = info
    return counts[slot], capacity - counts[slot]
