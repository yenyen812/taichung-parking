"""Import local TDX snapshots and estimate near-term off-street availability."""
import argparse
import csv
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from itertools import groupby
from zoneinfo import ZoneInfo

TAIPEI = ZoneInfo("Asia/Taipei")
DATABASE = Path(__file__).resolve().parent / "data" / "parking_history.sqlite3"


KH_DATABASE = DATABASE.with_name("kh_stations.sqlite3")


def ensure_history(db):
    db.execute("""CREATE TABLE IF NOT EXISTS parking_snapshots (
            car_park_id TEXT NOT NULL, observed_minute INTEGER NOT NULL,
            available INTEGER NOT NULL, capacity INTEGER,
            PRIMARY KEY (car_park_id, observed_minute)
        ) WITHOUT ROWID""")


def save_kh_stations(kind, records, timestamp):
    """只儲存全市公開站況，不記錄查詢地點或使用者。"""
    minute = int(timestamp.timestamp() // 300) * 5
    rows = []
    if kind == "bike":
        for item in records:
            uid = item.get("StationUID")
            if not uid or item.get("ServiceStatus") != 1:
                continue
            for prefix, field in (("bike_rent", "AvailableRentBikes"),
                                  ("bike_return", "AvailableReturnBikes")):
                value = item.get(field)
                if isinstance(value, int) and value >= 0:
                    rows.append((f"{prefix}:{uid}", minute, value, None))
    elif kind == "ev":
        stations = {}
        for item in records:
            station = item.get("StationID")
            point = item.get("ChargingPointID") or item.get("ConnectorID")
            status = item.get("ConnectorStatus")
            if station and point and status in (0, 1):
                points = stations.setdefault(station, {})
                points[point] = max(status, points.get(point, 0))
        for station, points in stations.items():
            rows.append((f"ev:{station}", minute, sum(points.values()), len(points)))
    else:
        raise ValueError(kind)
    with sqlite3.connect(KH_DATABASE) as db:
        ensure_history(db)
        db.executemany("INSERT OR REPLACE INTO parking_snapshots VALUES (?, ?, ?, ?)", rows)


def import_snapshots(paths):
    with sqlite3.connect(DATABASE) as db:
        ensure_history(db)
        for path in paths:
            def records():
                with path.open(encoding="utf-8-sig", newline="") as file:
                    for row in csv.DictReader(file):
                        if row["ServiceStatus"] not in ("", "1") or not row["CarParkID"]:
                            continue
                        try:
                            available = int(float(row["AvailableSpaces"]))
                            observed = datetime.fromisoformat(row["CollectedAt"])
                            capacity = int(float(row["TotalSpaces"])) if row["TotalSpaces"] else None
                        except (ValueError, OverflowError):
                            continue
                        if observed.tzinfo is None:
                            observed = observed.replace(tzinfo=TAIPEI)
                        if available < 0 or (capacity is not None and available > capacity):
                            continue
                        yield row["CarParkID"], int(observed.timestamp() // 60), available, capacity

            db.executemany("INSERT OR REPLACE INTO parking_snapshots VALUES (?, ?, ?, ?)", records())
        return db.execute("SELECT COUNT(*), COUNT(DISTINCT car_park_id) FROM parking_snapshots").fetchone()


def station_records(path):
    kind = "youbike" if path.name.startswith("youbike_") else "ev"
    with path.open(encoding="utf-8-sig", newline="") as file:
        for timestamp, batch in groupby(csv.DictReader(file), key=lambda row: row["CollectedAt"]):
            slot = datetime.fromisoformat(timestamp).timestamp() / 300
            minute = (int(slot) if "_Kaohsiung_" in path.name else round(slot)) * 5
            if kind == "youbike":
                for row in batch:
                    if row["ServiceStatus"] != "1" or not row["StationUID"]:
                        continue
                    for prefix, column in (("bike_rent", "AvailableRentBikes"),
                                           ("bike_return", "AvailableReturnBikes")):
                        value = row[column]
                        if value.isdigit():
                            yield f"{prefix}:{row['StationUID']}", minute, int(value), None
            else:
                total, available = {}, {}
                for row in batch:
                    station = row["StationID"]
                    point = row["ChargingPointID"] or row["ConnectorID"]
                    if not station or not point or row["ConnectorStatus"] not in ("0", "1"):
                        continue
                    total.setdefault(station, set()).add(point)
                    if row["ConnectorStatus"] == "1":
                        available.setdefault(station, set()).add(point)
                for station, points in total.items():
                    yield f"ev:{station}", minute, len(available.get(station, ())), len(points)


def import_station_snapshots(paths):
    for database in (DATABASE, KH_DATABASE):
        subset = [p for p in paths if ("_Kaohsiung_" in p.name) == (database == KH_DATABASE)]
        if subset:
            _import_stations(database, subset)


def _import_stations(database, paths):
    with sqlite3.connect(database) as db:
        ensure_history(db)
        for path in paths:
            db.executemany("INSERT OR REPLACE INTO parking_snapshots VALUES (?, ?, ?, ?)",
                           station_records(path))
        for prefix in ("ev", "bike_rent", "bike_return"):
            rows, stations = db.execute(
                "SELECT COUNT(*), COUNT(DISTINCT car_park_id) FROM parking_snapshots WHERE car_park_id GLOB ?",
                (f"{prefix}:*",),
            ).fetchone()
            print(f"{prefix}: {rows:,} batches × stations across {stations:,} stations")


def historical_at_arrival(db, park_id, departure, eta_minutes, interval=1, *, before=None):
    """Demo: choose the nearest time-of-day from earlier snapshots.

    Prefer the latest date when multiple snapshots are equally close.
    """
    arrival = (departure + timedelta(minutes=eta_minutes)).astimezone(TAIPEI)
    target = arrival.hour * 60 + arrival.minute
    cutoff = int(departure.timestamp() // 60)
    if before is not None:
        cutoff = min(cutoff, before)
    best = None
    for minute, available in db.execute(
        "SELECT observed_minute, available FROM parking_snapshots "
        "WHERE car_park_id = ? AND observed_minute < ?",
        (park_id, cutoff),
    ):
        stamp = datetime.fromtimestamp(minute * 60, TAIPEI)
        clock_minute = stamp.hour * 60 + stamp.minute
        gap = abs(clock_minute - target)
        gap = min(gap, 1440 - gap)
        if gap > max(5, interval):
            continue
        candidate = (gap, -minute, available)
        if best is None or candidate < best:
            best = candidate
    return best[2] if best is not None else None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="匯入 collect_parking.py 產出的路外停車 CSV")
    parser.add_argument("csv", nargs="+", type=Path)
    parser.add_argument("--stations", action="store_true", help="匯入 YouBike 或充電槍快照")
    args = parser.parse_args()
    if args.stations:
        import_station_snapshots(args.csv)
        raise SystemExit(0)
    rows, parks = import_snapshots(args.csv)
    print(f"歷史資料庫共有 {rows:,} 筆，涵蓋 {parks:,} 個停車場 ID。")
