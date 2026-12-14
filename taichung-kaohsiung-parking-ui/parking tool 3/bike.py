"""
YouBike：列出範圍內的站點，顯示可借車輛（一般 / 電輔）與可還空位

結構與 car.py 相同：抓資料 → 合併 → 算距離 → 篩選 → 排序
"""
import json
import os
import sys
import time

import pandas as pd

from common import ORIGINS, DEFAULT_ORIGIN, tdx_get, station_path, manhattan_m, walking_minutes

CITY = "Taichung"
STATION_PATH = f"/v2/Bike/Station/City/{CITY}"
AVAIL_PATH = f"/v2/Bike/Availability/City/{CITY}"

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLE_DIR = os.path.join(HERE, "data", "sample")
CACHE_DIR = os.path.join(HERE, "data", "cache")
STATIC_CACHE = os.path.join(CACHE_DIR, "bike_station_static.json")
STATIC_CACHE_HOURS = 24  # 站點基本資料存在本機，24 小時內不重新下載

LOW = 3  # 可借車輛或可還空位少於這個數字，標示為「車少」/「位少」


# ---------------------------------------------------------------
# 1. 抓資料
# ---------------------------------------------------------------
def _as_list(data):
    """TDX v2 Bike 通常直接回傳 list；也容忍包一層 dict。"""
    if isinstance(data, list):
        return data
    for key in ("BikeStations", "BikeAvailabilities", "Stations", "Availabilities"):
        if key in data:
            return data[key]
    return []


def _load_sample(name):
    with open(os.path.join(SAMPLE_DIR, name), encoding="utf-8") as f:
        return json.load(f)


def fetch_static(demo=False, force=False, city=CITY):
    """站點基本資料（名稱、座標、總車柱數）。下載一次後存在 data/cache/，24 小時內不再呼叫 TDX。"""
    path = station_path(STATION_PATH, city)
    cache = STATIC_CACHE if city == CITY else os.path.join(CACHE_DIR, f"bike_station_{city}.json")
    if demo:
        data = _load_sample("bike_station.json")
    elif (not force and os.path.exists(cache)
          and time.time() - os.path.getmtime(cache) < STATIC_CACHE_HOURS * 3600):
        with open(cache, encoding="utf-8") as f:
            data = json.load(f)
    else:
        data = tdx_get(path)
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(cache, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    return _as_list(data)


def fetch_live(demo=False, city=CITY):
    """即時可借 / 可還數量。回傳 (清單, 最新更新時間)。"""
    data = _load_sample("bike_availability.json") if demo else tdx_get(station_path(AVAIL_PATH, city))
    items = _as_list(data)
    times = [a.get("SrcUpdateTime") or a.get("UpdateTime") for a in items]
    times = [t for t in times if t]
    return items, (max(times) if times else None)


# ---------------------------------------------------------------
# 2. 清理與合併
# ---------------------------------------------------------------
def _zh(name):
    if isinstance(name, dict):
        return name.get("Zh_tw") or name.get("En") or ""
    return name or ""


def _clean_name(name):
    """站名常帶有「YouBike2.0_」前綴，去掉比較好讀。"""
    for prefix in ("YouBike2.0_", "YouBike1.0_", "YouBike_"):
        if name.startswith(prefix):
            return name[len(prefix):]
    return name


def _num(x):
    try:
        v = int(float(x))
    except (TypeError, ValueError):
        return None
    return v if v >= 0 else None


def build_table(stations, avails):
    """站點基本資料 + 即時資料，用 StationUID 合併。"""
    live = {a.get("StationUID"): a for a in avails}
    rows = []
    for s in stations:
        pos = s.get("StationPosition") or {}
        try:
            lat, lon = float(pos.get("PositionLat")), float(pos.get("PositionLon"))
        except (TypeError, ValueError):
            continue
        uid = s.get("StationUID")
        a = live.get(uid) or {}
        detail = a.get("AvailableRentBikesDetail") or {}
        rows.append({
            "StationUID": uid,
            "名稱": _clean_name(_zh(s.get("StationName"))),
            "站點地址": _zh(s.get("StationAddress")).strip() or "—",
            "lat": lat,
            "lon": lon,
            "總車柱": _num(s.get("BikesCapacity")),
            "營運中": a.get("ServiceStatus") == 1,
            "有即時資料": bool(a),
            "可借車輛": _num(a.get("AvailableRentBikes")),
            "一般車": _num(detail.get("GeneralBikes")),
            "電輔車": _num(detail.get("ElectricBikes")),
            "可還空位": _num(a.get("AvailableReturnBikes")),
        })
    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.drop_duplicates(subset="StationUID", keep="first").reset_index(drop=True)
    return df


# ---------------------------------------------------------------
# 3. 列出範圍內站點，依距離排序
# ---------------------------------------------------------------
def status_of(r):
    if not r["營運中"]:
        return "暫停營運"
    rent, ret = r["可借車輛"] or 0, r["可還空位"] or 0
    if rent == 0 and ret == 0:
        return "無車無位"
    if ret == 0:
        return "車位已滿"
    if rent == 0:
        return "無車可借"
    if rent < LOW or ret < LOW:
        return "車少" if rent < LOW else "位少"
    return "正常"


def nearby(df, origin=DEFAULT_ORIGIN, radius_m=500):
    """範圍內有即時資料的站點，依曼哈頓距離由近到遠排序。"""
    lat0, lon0 = ORIGINS[origin] if isinstance(origin, str) else origin
    df = df.copy()
    df["距離_m"] = df.apply(lambda r: manhattan_m(lat0, lon0, r.lat, r.lon), axis=1).round(0)
    df = df[(df["距離_m"] <= radius_m) & df["有即時資料"]].copy()
    if df.empty:
        return df
    df["步行_分"] = df["距離_m"].apply(lambda d: max(1, round(walking_minutes(d))))
    df["狀態"] = df.apply(status_of, axis=1)
    df = df.sort_values("距離_m").reset_index(drop=True)
    df.index = df.index + 1
    df.index.name = "排名"
    return df


# ---------------------------------------------------------------
# 指令列：python bike.py [inspect|demo|live]
# ---------------------------------------------------------------
def inspect():
    stations = fetch_static()
    avails, ut = fetch_live()
    print(f"站點 {len(stations)} 筆；即時資料 {len(avails)} 筆；最新更新 {ut}")
    print("\n=== 站點第一筆 ===")
    print(json.dumps(stations[0], ensure_ascii=False, indent=2)[:1500])
    print("\n=== 即時第一筆 ===")
    print(json.dumps(avails[0], ensure_ascii=False, indent=2)[:1500])


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "demo"
    if mode == "inspect":
        inspect()
        return
    demo = mode == "demo"
    df = build_table(fetch_static(demo), fetch_live(demo)[0])
    res = nearby(df)
    pd.set_option("display.width", 250)
    pd.set_option("display.max_rows", None)
    print(f"範圍內 YouBike 站點 {len(res)} 個")
    if not res.empty:
        print(res[["名稱", "狀態", "可借車輛", "一般車", "電輔車", "可還空位", "距離_m", "步行_分"]])


if __name__ == "__main__":
    main()
