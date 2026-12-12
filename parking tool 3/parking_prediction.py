"""Import local TDX snapshots and estimate near-term off-street availability."""
import argparse
import csv
import gzip
import shutil
import tempfile
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from itertools import groupby
from zoneinfo import ZoneInfo

TAIPEI = ZoneInfo("Asia/Taipei")
DATABASE = Path(__file__).resolve().parent / "data" / "parking_history.sqlite3"



def restore_demo_database():
    """Restore the bundled history on first startup, without overwriting a local DB."""
    archive = DATABASE.with_name("parking_history.demo.gz")
    if DATABASE.exists() or not archive.exists():
        return
    target = None
    try:
        # Windows cannot rename or delete an open NamedTemporaryFile.
        with tempfile.NamedTemporaryFile(dir=DATABASE.parent, suffix=".sqlite3", delete=False) as temp:
            target = Path(temp.name)
            with gzip.open(archive, "rb") as source:
                shutil.copyfileobj(source, temp)

        # A SQLite connection context commits/rolls back, but does not close.
        # Close explicitly before replacing the temporary file on Windows.
        with closing(sqlite3.connect(target)) as db:
            if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise RuntimeError("Demo historical database integrity check failed")

        if not DATABASE.exists():
            target.replace(DATABASE)
    finally:
        if target is not None:
            target.unlink(missing_ok=True)



restore_demo_database()


def import_snapshots(paths):
    with sqlite3.connect(DATABASE) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS parking_snapshots (
            car_park_id TEXT NOT NULL, observed_minute INTEGER NOT NULL,
            available INTEGER NOT NULL, capacity INTEGER,
            PRIMARY KEY (car_park_id, observed_minute)
        ) WITHOUT ROWID""")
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
            minute = round(datetime.fromisoformat(timestamp).timestamp() / 300) * 5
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
    with sqlite3.connect(DATABASE) as db:
        for path in paths:
            db.executemany("INSERT OR REPLACE INTO parking_snapshots VALUES (?, ?, ?, ?)",
                           station_records(path))
        for prefix in ("ev", "bike_rent", "bike_return"):
            rows, stations = db.execute(
                "SELECT COUNT(*), COUNT(DISTINCT car_park_id) FROM parking_snapshots WHERE car_park_id GLOB ?",
                (f"{prefix}:*",),
            ).fetchone()
            print(f"{prefix}: {rows:,} batches × stations across {stations:,} stations")


def historical_at_arrival(db, park_id, departure, eta_minutes, interval=1):
    """Demo: choose the nearest time-of-day from earlier snapshots.

    Prefer the latest date when multiple snapshots are equally close.
    """
    arrival = (departure + timedelta(minutes=eta_minutes)).astimezone(TAIPEI)
    target = arrival.hour * 60 + arrival.minute
    cutoff = int(departure.timestamp() // 60)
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
