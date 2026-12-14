"""收集臺中路外停車及臺中或高雄的充電槍與 YouBike 歷史快照。"""
import argparse
import csv
import logging
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT / "parking tool 3"
TAIPEI = ZoneInfo("Asia/Taipei")


def parking_rows(records):
    import car

    for row in records:
        park_id = row.get("CarParkID")
        if not park_id:
            continue
        spaces = row.get("Availabilities") or []
        if spaces and not any(item.get("SpaceType") == car.CAR_SPACE_TYPE for item in spaces):
            continue
        total, available = car._car_spaces(row)
        yield {
            "CarParkID": park_id,
            "TotalSpaces": total,
            "AvailableSpaces": available,
            "ServiceStatus": row.get("ServiceStatus"),
            "SourceTime": row.get("DataCollectTime"),
        }


def ev_rows(records):
    for row in records:
        if row.get("StationID") and row.get("ConnectorID"):
            yield {
                "StationID": row["StationID"],
                "ChargingPointID": row.get("ChargingPointID"),
                "ConnectorID": row["ConnectorID"],
                "ConnectorType": row.get("ConnectorType"),
                "ConnectorStatus": row.get("ConnectorStatus"),
                "SourceTime": row.get("LastUpdateTime"),
            }


def bike_rows(records):
    import bike

    for row in records:
        if not row.get("StationUID"):
            continue
        detail = row.get("AvailableRentBikesDetail") or {}
        yield {
            "StationUID": row["StationUID"],
            "AvailableRentBikes": bike._num(row.get("AvailableRentBikes")),
            "AvailableReturnBikes": bike._num(row.get("AvailableReturnBikes")),
            "GeneralBikes": bike._num(detail.get("GeneralBikes")),
            "ElectricBikes": bike._num(detail.get("ElectricBikes")),
            "ServiceStatus": row.get("ServiceStatus"),
            "SourceTime": row.get("SrcUpdateTime") or row.get("UpdateTime"),
        }


def save_snapshot(folder, name, path, fetch, normalize):
    from common import API_BASE

    records, feed_time = fetch()
    now = datetime.now(TAIPEI)
    rows = list(normalize(records))
    if not rows:
        raise ValueError("本次沒有可寫入的資料")
    file_path = folder / f"{name}_{now:%Y-%m-%d}.csv"
    shared = {"CollectedAt": now.isoformat(), "FeedUpdateTime": feed_time,
              "Source": API_BASE + path}
    header_needed = not file_path.exists() or file_path.stat().st_size == 0
    with file_path.open("a", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=[*shared, *rows[0]])
        if header_needed:
            writer.writeheader()
        writer.writerows(shared | row for row in rows)
    logging.info("%s | %d 筆", file_path.name, len(rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", choices=["Taichung", "Kaohsiung"], default="Taichung")
    parser.add_argument("--once", action="store_true", help="只抓一輪，驗證後停止")
    parser.add_argument("--hours", type=float, default=24, help="執行時數，預設 24")
    args = parser.parse_args()
    if not 0 < args.hours < float("inf"):
        parser.error("--hours 必須是大於零的有限數值")
    sys.path.insert(0, str(PROJECT))
    try:
        import bike
        import car
        import ev
    except ModuleNotFoundError as error:
        parser.exit(1, f"缺少套件 {error.name}。請先執行 run.py 安裝，再用同一個 Python 啟動收集器。\n")

    folder = ROOT / "parking_snapshots"
    folder.mkdir(exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(),
                                  logging.FileHandler(folder / "collector.log", encoding="utf-8")])
    sources = [
        ("offstreet", car.AVAIL_PATH, car.fetch_live, parking_rows, 60),
        ("ev_connectors", ev.LIVE_PATH, ev.fetch_live, ev_rows, 300),
        ("youbike", bike.AVAIL_PATH, bike.fetch_live, bike_rows, 300),
    ]
    if args.city == "Kaohsiung":
        from common import station_path
        from parking_prediction import save_kh_stations
        def capture(module, kind):
            records, updated = module.fetch_live(city=args.city)
            save_kh_stations(kind, records, datetime.now(TAIPEI))
            return records, updated
        sources = [
            ("ev_connectors_Kaohsiung", station_path(ev.LIVE_PATH, args.city),
             lambda: capture(ev, "ev"), ev_rows, 300),
            ("youbike_Kaohsiung", station_path(bike.AVAIL_PATH, args.city),
             lambda: capture(bike, "bike"), bike_rows, 300),
        ]
    start = time.monotonic()
    end = start + args.hours * 3600
    next_at = {name: start for name, *_ in sources}
    last_request = None
    while True:
        failed = False
        for name, path, fetch, normalize, interval in sources:
            now = time.monotonic()
            if not args.once and not next_at[name] <= now < end:
                continue
            if last_request is not None:
                time.sleep(max(0, last_request + 5 - time.monotonic()))
            if not args.once and time.monotonic() >= end:
                break
            last_request = time.monotonic()
            try:
                save_snapshot(folder, name, path, fetch, normalize)
            except Exception as error:
                failed = True
                response = getattr(error, "response", None)
                status = f"HTTP {response.status_code}" if response is not None else type(error).__name__
                logging.error("%s | 抓取或寫入失敗 (%s)", name, status)
            elapsed = time.monotonic() - start
            next_at[name] = start + (int(elapsed // interval) + 1) * interval
        if args.once:
            return int(failed)
        wake_at = min(end, *next_at.values())
        time.sleep(max(0, wake_at - time.monotonic()))
        if time.monotonic() >= end:
            return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\n已停止，先前寫入的 CSV 仍在 parking_snapshots。")
