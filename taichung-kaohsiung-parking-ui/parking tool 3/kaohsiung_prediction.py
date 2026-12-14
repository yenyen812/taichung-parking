"""高雄小客車 V2 每週預測。輸入時間使用台灣當地時間。"""
from datetime import timedelta
from functools import lru_cache
import gzip
import json
from pathlib import Path

TABLE = Path(__file__).resolve().parent / "data" / "kaohsiung_v2.json.gz"


@lru_cache(maxsize=1)
def _load(version):
    with gzip.open(TABLE, "rt", encoding="utf-8") as f:
        data = json.load(f)
    if not data or any(len(series) != 2016 for series in data.values()):
        raise ValueError("高雄預測表不完整")
    return data


def forecasts(park_ids, departure, target, etas):
    weekly = _load(TABLE.stat().st_mtime_ns)
    result = {}
    for index, park_id in park_ids.items():
        arrival = target
        if arrival is None:
            minutes = etas.get(index)
            if minutes is None:
                result[index] = "未取得車程"
                continue
            arrival = departure + timedelta(minutes=float(minutes))
        series = weekly.get(park_id)
        slot = arrival.weekday() * 288 + arrival.hour * 12 + arrival.minute // 5
        result[index] = series[slot] if series is not None else "無預測資料"
    return result


if __name__ == "__main__":
    # 僅更新預測表時需要 pandas 和 pyarrow
    import sys
    import pandas as pd
    frame = pd.read_parquet(sys.argv[1])
    cars = frame.loc[frame.SpaceType == 1].sort_values(["CarParkID", "day", "slot"])
    data = {}
    for park_id, rows in cars.groupby("CarParkID"):
        if ((rows.day - 1) * 288 + rows.slot).tolist() != list(range(2016)):
            raise ValueError(park_id)
        if not rows.spaces.between(0, rows.capacity).all():
            raise ValueError(park_id)
        data[park_id] = rows.spaces.tolist()
    if not data:
        raise ValueError("找不到小客車資料")
    TABLE.write_bytes(gzip.compress(json.dumps(data, separators=(",", ":")).encode(), mtime=0))
    print(len(data), TABLE.stat().st_size)
