"""
電動車：列出範圍內的充電站，顯示充電樁 / 充電槍數量、目前可用的充電槍、充電費與停車費

資料來源（TDX 綠色運輸－充電樁，CityEVCharging）：
  /v1/EV/Station/City/Taichung              充電站基本資料（名稱、座標、樁數、槍數、費率文字）
  /v1/EV/ConnectorLiveStatus/City/Taichung  充電槍即時狀態（每分鐘更新）
兩者以 StationID 合併。

充電槍狀態 ConnectorStatus：1 = 可使用、0 = 不可使用（依充電站資訊介接規格）。
充電槍功率 Power：1 = 慢充、2 = 快充（由實際資料判斷：Power 1 為 7kW 交流、Power 2 為 120kW 直流）。
"""
import json
import os
import re
from collections import defaultdict
import sys
import time

import pandas as pd

from common import ORIGINS, DEFAULT_ORIGIN, tdx_get, station_path, manhattan_m, walking_minutes

CITY = "Taichung"
STATION_PATH = f"/v1/EV/Station/City/{CITY}"
LIVE_PATH = f"/v1/EV/ConnectorLiveStatus/City/{CITY}"

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLE_DIR = os.path.join(HERE, "data", "sample")
CACHE_DIR = os.path.join(HERE, "data", "cache")
STATIC_CACHE = os.path.join(CACHE_DIR, "ev_station_static.json")
STATIC_CACHE_HOURS = 24  # 充電站基本資料存在本機，24 小時內不重新下載

AVAILABLE = 1  # ConnectorStatus：1 可使用、0 不可使用
FAST, SLOW = 2, 1  # Connectors[].Power：2 快充、1 慢充


# ---------------------------------------------------------------
# 1. 抓資料
# ---------------------------------------------------------------
def _unwrap(data, key):
    if isinstance(data, list):
        return data, None
    return data.get(key, []), data.get("UpdateTime")


def _load_sample(name):
    with open(os.path.join(SAMPLE_DIR, name), encoding="utf-8") as f:
        return json.load(f)


def fetch_static(demo=False, force=False, city=CITY):
    """充電站基本資料。下載一次後存在 data/cache/，24 小時內不再呼叫 TDX。"""
    path = station_path(STATION_PATH, city)
    cache = STATIC_CACHE if city == CITY else os.path.join(CACHE_DIR, f"ev_station_{city}.json")
    if demo:
        data = _load_sample("ev_station.json")
    elif (not force and os.path.exists(cache)
          and time.time() - os.path.getmtime(cache) < STATIC_CACHE_HOURS * 3600):
        with open(cache, encoding="utf-8") as f:
            data = json.load(f)
    else:
        data = tdx_get(path)
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(cache, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    stations, _ = _unwrap(data, "Stations")
    return stations


def fetch_connectors(city):
    path = station_path("/v1/EV/Connector/City/Taichung", city)
    return _unwrap(tdx_get(path), "Connectors")[0]


def fetch_live(demo=False, city=CITY):
    """充電槍即時狀態。回傳 (清單, 更新時間)。"""
    data = _load_sample("ev_live.json") if demo else tdx_get(station_path(LIVE_PATH, city))
    return _unwrap(data, "LiveStatuses")


# ---------------------------------------------------------------
# 2. 清理與合併
# ---------------------------------------------------------------
def _zh(name):
    if isinstance(name, dict):
        return name.get("Zh_tw") or name.get("En") or ""
    return name or ""


def _int(x):
    try:
        return int(x)
    except (TypeError, ValueError):
        return None


def clean_rate(text):
    """
    把費率文字整理得好讀一點：
      「計度/固定/12 元每度」              →「12 元每度」
      「計時/平日/20元每小時, 計時/假日/50元每小時」→「平日 20元每小時、假日 50元每小時」
    格式不符合的就保留原文。
    """
    if not text:
        return "–"
    parts = []
    for seg in str(text).replace("，", ",").split(","):
        seg = seg.strip()
        bits = [b.strip() for b in seg.split("/")]
        if len(bits) == 3:
            day, price = bits[1], bits[2]
            parts.append(price if day in ("固定", "每日", "") else f"{day} {price}")
        elif seg:
            parts.append(seg)
    return "、".join(parts) if parts else str(text)


def build_table(stations, lives, connectors=()):
    """充電站基本資料 + 充電槍即時狀態（以 StationID 合併）。"""
    available_keys = {(r.get("StationID"), r.get("ChargingPointID"), r.get("ConnectorID"))
                      for r in lives if r.get("ConnectorStatus") == AVAILABLE}
    station_power = defaultdict(set)
    available_power = defaultdict(set)
    station_modes = defaultdict(set)
    available_modes = defaultdict(set)
    for spec in connectors:
        match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(kw|w)\s*",
                             str(spec.get("PowerRating", "")), re.I)
        if not match:
            continue
        kw = float(match[1]) / (1000 if match[2].lower() == "w" else 1)
        if kw <= 0:
            continue
        key = (spec.get("StationID"), spec.get("ChargingPointID"), spec.get("ConnectorID"))
        mode = spec.get("Power")
        station_modes[key[0], kw].add(mode)
        station_power[key[0]].add(kw)
        if all(key) and key in available_keys:
            available_power[key[0]].add(kw)
            available_modes[key[0], kw].add(mode)

    live_total, live_ok = {}, {}
    for s in lives:
        sid = s.get("StationID")
        live_total[sid] = live_total.get(sid, 0) + 1
        if s.get("ConnectorStatus") == AVAILABLE:
            live_ok[sid] = live_ok.get(sid, 0) + 1
    # 以充電樁計：一個樁有幾支槍，同時通常只能充一台車，樁上有任一支槍可用就算一個可充電位
    pile_all, pile_ok = {}, {}
    for s in lives:
        pid = s.get("ChargingPointID") or s.get("ConnectorID")
        pile_all.setdefault(s.get("StationID"), set()).add(pid)
        if s.get("ConnectorStatus") == AVAILABLE:
            pile_ok.setdefault(s.get("StationID"), set()).add(pid)

    rows = []
    for st in stations:
        try:
            lat, lon = float(st.get("PositionLat")), float(st.get("PositionLon"))
        except (TypeError, ValueError):
            continue
        sid = st.get("StationID")
        conns = st.get("Connectors") or []
        n_conn = sum(_int(c.get("Quantity")) or 0 for c in conns)
        n_fast = sum(_int(c.get("Quantity")) or 0 for c in conns if c.get("Power") == FAST)
        n_slow = sum(_int(c.get("Quantity")) or 0 for c in conns if c.get("Power") == SLOW)
        has_live = sid in live_total
        address = (st.get("Location") or {}).get("Address") or ""
        if isinstance(address, dict):
            address = "".join(str(address.get(k) or "") for k in
                              ("City", "Town", "Village", "Road", "Section", "Lane", "Alley", "No"))
        rows.append({
            "站點地址": address,
            "StationID": sid,
            "名稱": _zh(st.get("StationName")),
            "lat": lat,
            "lon": lon,
            "充電車位": _int(st.get("Spaces")),
            "充電樁": _int(st.get("ChargingPoints")),
            "充電槍": n_conn or None,
            "快充槍": n_fast,
            "慢充槍": n_slow,
            "有即時資料": has_live,
            "可用充電槍": live_ok.get(sid, 0) if has_live else None,
            "即時槍數": live_total.get(sid) if has_live else None,
            "可用充電樁": len(pile_ok.get(sid, ())) if has_live else None,
            # 總樁數：有即時資料就用即時資料的樁數，和「可充」用同一份資料才不會兜不起來
            "總充電樁": len(pile_all[sid]) if has_live else _int(st.get("ChargingPoints")),
            "功率標籤": "可用槍額定功率" if live_ok.get(sid) else "本站槍額定功率",
            "估算功率": {kw: (available_modes if live_ok.get(sid) else station_modes)[sid, kw]
                         for kw in sorted(available_power[sid] if live_ok.get(sid) else station_power[sid])},
            "充電費原文": st.get("ChargingRate") or "",
            "停車費原文": st.get("ParkingRate") or "",
            "槍額定功率": " / ".join(f"{kw:g} kW" for kw in sorted(
                available_power[sid] if live_ok.get(sid) else station_power[sid])) or "未提供",
            "充電費": clean_rate(st.get("ChargingRate")),
            "停車費": clean_rate(st.get("ParkingRate")),
            "營業時間": st.get("ServiceTime") or "–",
            "樓層": st.get("Floors") or "–",
        })
    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.drop_duplicates(subset="StationID", keep="first").reset_index(drop=True)
    return df


# ---------------------------------------------------------------
# 3. 列出範圍內充電站，依距離排序
# ---------------------------------------------------------------
def status_of(r):
    if not r["有即時資料"]:
        return "無即時資料"
    return "有空槍" if (r["可用充電槍"] or 0) > 0 else "目前無空槍"


def nearby(df, origin=DEFAULT_ORIGIN, radius_m=500):
    """
    範圍內「所有」充電站（包含沒有即時資料的，因為充電樁數與價格仍有參考價值），
    依曼哈頓距離由近到遠排序。
    """
    lat0, lon0 = ORIGINS[origin] if isinstance(origin, str) else origin
    df = df.copy()
    df["距離_m"] = df.apply(lambda r: manhattan_m(lat0, lon0, r.lat, r.lon), axis=1).round(0)
    df = df[df["距離_m"] <= radius_m].copy()
    if df.empty:
        return df
    df["步行_分"] = df["距離_m"].apply(lambda d: max(1, round(walking_minutes(d))))
    df["狀態"] = df.apply(status_of, axis=1)
    df = df.sort_values("距離_m").reset_index(drop=True)
    df.index = df.index + 1
    df.index.name = "排名"
    return df


# ---------------------------------------------------------------
# 指令列：python ev.py [demo|live]
# ---------------------------------------------------------------
def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "demo"
    demo = mode == "demo"
    stations = fetch_static(demo)
    lives, ut = fetch_live(demo)
    df = build_table(stations, lives)
    print(f"台中充電站 {len(df)} 個；有即時資料 {int(df['有即時資料'].sum())} 個；即時資料 {ut}")
    res = nearby(df)
    pd.set_option("display.width", 250)
    pd.set_option("display.max_rows", None)
    print(f"範圍內充電站 {len(res)} 個")
    if not res.empty:
        print(res[["名稱", "狀態", "充電樁", "充電槍", "快充槍", "慢充槍", "可用充電槍",
                   "充電費", "停車費", "距離_m", "步行_分"]])


if __name__ == "__main__":
    main()
