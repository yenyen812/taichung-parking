"""
汽車停車場：抓資料 → 合併 → 算距離 → 篩選 → 估費用 → 排序

之後做電動車 / YouBike 時，照這個檔案的結構複製一份（ev.py / bike.py），
只要改「抓哪些 API」「車位欄位叫什麼」「費用怎麼算」三個地方。
"""
import csv
import json
import math
import os
import re
import sys
import time

import pandas as pd

from common import ORIGINS, DEFAULT_ORIGIN, tdx_get, manhattan_m, walking_minutes

CITY = "Taichung"
CARPARK_PATH = f"/v1/Parking/OffStreet/CarPark/City/{CITY}"
AVAIL_PATH = f"/v1/Parking/OffStreet/ParkingAvailability/City/{CITY}"
ENTRANCE_PATH = f"/v1/Parking/OffStreet/ParkingEntranceExit/City/{CITY}"

# TDX 的 Availabilities 會依車位種類拆開。哪個代碼是「小汽車」
# 請先跑 `python car.py inspect` 看實際資料再確認，必要時修改這裡。
CAR_SPACE_TYPE = 1

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLE_DIR = os.path.join(HERE, "data", "sample")
MANUAL_FARE_CSV = os.path.join(HERE, "data", "fares_manual.csv")
CACHE_DIR = os.path.join(HERE, "data", "cache")
STATIC_CACHE = os.path.join(CACHE_DIR, "carpark_static.json")
STATIC_CACHE_HOURS = 24  # 停車場基本資料存在本機，24 小時內不重新下載


# ---------------------------------------------------------------
# 1. 抓資料
# ---------------------------------------------------------------
def _unwrap(data, key):
    """TDX v1 回傳通常是 {"UpdateTime":..., key:[...]}；也容忍直接回傳 list。"""
    if isinstance(data, list):
        return data, None
    return data.get(key, []), data.get("UpdateTime")


def _load_sample(name):
    with open(os.path.join(SAMPLE_DIR, name), encoding="utf-8") as f:
        return json.load(f)


def fetch_static(demo=False, force=False):
    """
    停車場基本資料（名稱、座標、收費）。很少變動，所以下載一次後存在
    data/cache/，24 小時內直接讀本機檔案，不再呼叫 TDX。force=True 強制重新下載。
    """
    if demo:
        data = _load_sample("carpark.json")
    elif (not force and os.path.exists(STATIC_CACHE)
          and time.time() - os.path.getmtime(STATIC_CACHE) < STATIC_CACHE_HOURS * 3600):
        with open(STATIC_CACHE, encoding="utf-8") as f:
            data = json.load(f)
    else:
        data = tdx_get(CARPARK_PATH)
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(STATIC_CACHE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    parks, _ = _unwrap(data, "CarParks")
    return parks


def fetch_entrances():
    """以 CarParkID 索引第一個有效的入口或共用出入口座標。"""
    data = tdx_get(ENTRANCE_PATH)
    records, _ = _unwrap(data, "ParkingEntranceExits")
    by_id = {}
    for row in records:
        park_id = row.get("CarParkID")
        if not park_id or park_id in by_id:
            continue
        candidates = (row.get("Entrances") or []) + (row.get("EntranceExits") or [])
        for candidate in candidates:
            position = candidate.get("Position") or {}
            lat = _to_num(position.get("PositionLat"))
            lon = _to_num(position.get("PositionLon"))
            if lat is not None and lon is not None and 0 < lat <= 90 and 0 < lon <= 180:
                by_id[park_id] = (lat, lon)
                break
    return by_id


def fetch_live(demo=False):
    """即時剩餘車位。回傳 (清單, 更新時間)。"""
    data = _load_sample("availability.json") if demo else tdx_get(AVAIL_PATH)
    return _unwrap(data, "ParkingAvailabilities")


def fetch_raw(demo=False):
    """回傳 (停車場靜態清單, 即時車位清單, 即時資料更新時間)。demo=True 用範例資料。"""
    parks = fetch_static(demo)
    avails, update_time = fetch_live(demo)
    return parks, avails, update_time


# ---------------------------------------------------------------
# 2. 清理與合併
# ---------------------------------------------------------------
def _zh(name):
    if isinstance(name, dict):
        return name.get("Zh_tw") or name.get("En") or ""
    return name or ""


def _to_num(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v


def _car_spaces(av):
    """
    從即時資料取出小汽車的 (總車位, 剩餘車位)；負數代表無資料，轉成 None。
    有分車種（Availabilities）時只看小汽車；沒有小汽車車位就回傳 (None, None)，
    不會把機車格當成汽車車位。
    """
    total = avail = None
    items = av.get("Availabilities") or []
    if items:
        for item in items:
            if item.get("SpaceType") == CAR_SPACE_TYPE:
                total = _to_num(item.get("NumberOfSpaces"))
                avail = _to_num(item.get("AvailableSpaces"))
                break
    else:
        total = _to_num(av.get("TotalSpaces"))
        avail = _to_num(av.get("AvailableSpaces"))
    if avail is not None and avail < 0:
        avail = None
    if total is not None and total < 0:
        total = None
    return total, avail


CAR_WORDS = ("汽車", "小型車", "小客車", "大型車", "汽機車")


def is_motorcycle_lot(p, av):
    """
    判斷是不是機車停車場（汽車模式不列入），符合任一條就算：
      1. 基本資料 IsMotorcycle = 1
      2. 名稱有「機車」（但沒有「汽車」「汽機車」等字）
      3. 收費說明只講機車，完全沒提到汽車
      4. 即時資料有分車種，但沒有小汽車車位
    """
    if p.get("IsMotorcycle") == 1:
        return True
    name = _zh(p.get("CarParkName"))
    if "機車" in name and not any(w in name for w in CAR_WORDS):
        return True
    fare = p.get("FareDescription", "") or ""
    if "機車" in fare and not any(w in fare for w in CAR_WORDS):
        return True
    items = (av or {}).get("Availabilities") or []
    if items and not any(i.get("SpaceType") == CAR_SPACE_TYPE for i in items):
        return True
    return False


def is_monthly_only(p):
    """全月租停車場（一般訪客不能臨停）：名稱有【月租】或收費寫「全月租」。"""
    name = _zh(p.get("CarParkName"))
    fare = p.get("FareDescription", "") or ""
    return "【月租】" in name or "全月租" in fare


def build_table(parks, avails):
    """把靜態資料和即時資料用 CarParkID 合併成一張 DataFrame。"""
    live_by_id = {a.get("CarParkID"): a for a in avails}
    rows = []
    for p in parks:
        pos = p.get("CarParkPosition") or {}
        lat, lon = _to_num(pos.get("PositionLat")), _to_num(pos.get("PositionLon"))
        if lat is None or lon is None:
            continue  # 沒座標無法算距離，直接丟掉
        cid = p.get("CarParkID")
        av = live_by_id.get(cid)
        if is_motorcycle_lot(p, av):
            continue  # 機車停車場，汽車模式不列入
        total, avail = _car_spaces(av) if av else (None, None)
        rows.append({
            "CarParkID": cid,
            "名稱": _zh(p.get("CarParkName")),
            "地址": p.get("Address", ""),
            "lat": lat,
            "lon": lon,
            "收費說明": p.get("FareDescription", "") or "",
            "僅月租": is_monthly_only(p),
            "有充電": p.get("EVRechargingAvailable") == 1,
            "總車位": total,
            "剩餘車位": avail,
            "有即時資料": avail is not None,
            "資料時間": (av or {}).get("DataCollectTime") or (av or {}).get("SrcUpdateTime"),
        })
    df = pd.DataFrame(rows)
    if not df.empty:
        # TDX 基本資料裡同一個 CarParkID 會重複出現多次，只保留一筆
        df = df.drop_duplicates(subset="CarParkID", keep="first").reset_index(drop=True)
    return df


# ---------------------------------------------------------------
# 3. 收費解析
# ---------------------------------------------------------------
_SPLIT = re.compile(r"[，,；;。\n]")
RE_HALF = [
    re.compile(r"每\s*半\s*小?時\s*\$?\s*(\d+)\s*元"),                 # 每半小時20元
    re.compile(r"(\d+)\s*元\s*/\s*半\s*小?時"),                         # 20元/半小時
    re.compile(r"每\s*30\s*分(?:鐘)?\s*\$?\s*(\d+)\s*元?"),             # 每30分鐘$50元
    re.compile(r"\$?\s*(\d+)\s*元\s*/\s*30\s*分(?:鐘)?"),                 # 20元/30分鐘
]
RE_HOUR = [
    re.compile(r"每\s*(?:1\s*|一\s*)?小?時\s*\$?\s*(\d+)\s*元?"),      # 每小時30元、每小時$40
    re.compile(r"\$?\s*(\d+)\s*元\s*/\s*(?:1\s*)?小?時"),                # 40元/時、40元/小時
    re.compile(r"\$?\s*(\d+)\s*元?\s*/\s*(?:hr|HR|Hr|h|H)\b"),          # 50元/HR、$50/hr
]
RE_CAP = [
    re.compile(r"(?:當日|每日|單日|全日)\s*(?:每次)?\s*(?:收費)?\s*(?:最高|上限)\s*(?:收費)?\s*(?:金額)?\s*(?:為)?\s*\$?\s*(\d+)\s*元"),
]
RE_ONCE = [
    re.compile(r"(?:計次|每次|單次)\s*(?:收費)?\s*\$?\s*(\d+)\s*元"),     # 每次100元
    re.compile(r"\$?\s*(\d+)\s*元\s*/\s*次"),                          # 50元/次
]


def _first(patterns, text):
    for pat in patterns:
        m = pat.search(text)
        if m:
            return int(m.group(1))
    return None


def parse_fare(text):
    """
    從收費文字抓出小汽車費率。回傳 dict：
      hourly（每小時）、half_hour（每半小時）、daily_cap（當日上限）、per_entry（計次）
    抓不到的欄位是 None。只保留跟汽車有關的句子（排除只講機車的句子）。
    """
    segs = [s for s in _SPLIT.split(text or "") if s.strip()]
    car_segs = [s for s in segs if not ("機車" in s and "汽車" not in s and "小型車" not in s)]
    t = " ".join(car_segs)
    return {
        "half_hour": _first(RE_HALF, t),
        "hourly": _first(RE_HOUR, t),
        "daily_cap": _first(RE_CAP, t),
        "per_entry": _first(RE_ONCE, t),
    }


def load_manual_fares():
    """人工整理的費率（優先於自動解析）。欄位：CarParkID,hourly,half_hour,daily_cap,per_entry,note"""
    if not os.path.exists(MANUAL_FARE_CSV):
        return {}
    out = {}
    with open(MANUAL_FARE_CSV, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            out[row["CarParkID"]] = {k: (int(row[k]) if row.get(k) else None)
                                     for k in ("hourly", "half_hour", "daily_cap", "per_entry")}
    return out


def estimate_cost(fare, hours):
    """依停留時數估算費用（不足一單位以一單位計）。無法估算回傳 None。"""
    if fare.get("per_entry") is not None and fare.get("hourly") is None and fare.get("half_hour") is None:
        return fare["per_entry"]
    if fare.get("half_hour") is not None:
        cost = math.ceil(hours * 2) * fare["half_hour"]
    elif fare.get("hourly") is not None:
        cost = math.ceil(hours) * fare["hourly"]
    else:
        return None
    if fare.get("daily_cap") is not None:
        days = math.ceil(hours / 24)
        cost = min(cost, fare["daily_cap"] * days)
    return cost


# ---------------------------------------------------------------
# 4. 列出半徑內所有停車場，依距離排序
# ---------------------------------------------------------------
def status_of(avail):
    if avail is None or pd.isna(avail):
        return "無即時資料"
    if avail <= 0:
        return "已滿"
    if avail < 10:
        return "車位少"
    return "有空位"


def nearby(df, origin=DEFAULT_ORIGIN, radius_m=500, hours=2.0, exclude_monthly=True,
           include_no_live=True):
    """
    距離採曼哈頓距離（南北 + 東西），篩選範圍也以曼哈頓距離計算。
    列出原點半徑內「所有」停車場（車位 0、無即時資料都保留），依距離由近到遠排序。
    另外標出「建議前往」：距離最近、且目前還有空位的那一個。
    """
    lat0, lon0 = ORIGINS[origin] if isinstance(origin, str) else origin
    df = df.copy()
    df["距離_m"] = df.apply(lambda r: manhattan_m(lat0, lon0, r.lat, r.lon), axis=1).round(0)
    df = df[df["距離_m"] <= radius_m].copy()
    if exclude_monthly:
        df = df[~df["僅月租"]]
    if not include_no_live:
        df = df[df["有即時資料"]]
    if df.empty:
        return df

    df["步行_分"] = df["距離_m"].apply(lambda d: max(1, round(walking_minutes(d))))
    df["狀態"] = df["剩餘車位"].apply(status_of)

    manual = load_manual_fares()
    fares = [manual.get(cid) or parse_fare(txt) for cid, txt in zip(df["CarParkID"], df["收費說明"])]
    df["費率來源"] = ["人工整理" if cid in manual else "自動解析" for cid in df["CarParkID"]]
    df["預估費用"] = [estimate_cost(f, hours) for f in fares]

    df = df.sort_values("距離_m").reset_index(drop=True)
    df.index = df.index + 1
    df.index.name = "排名"

    df["建議"] = ""
    ok = df[df["剩餘車位"].fillna(0) > 0]
    if not ok.empty:
        df.loc[ok.index[0], "建議"] = "★ 建議前往"
    return df


# ---------------------------------------------------------------
# 指令列：python car.py [inspect|demo|live]
# ---------------------------------------------------------------
def inspect():
    """印出第一筆原始資料與車位種類，用來確認欄位名稱和 CAR_SPACE_TYPE。"""
    parks, avails, ut = fetch_raw()
    print(f"停車場靜態資料 {len(parks)} 筆；即時資料 {len(avails)} 筆；更新時間 {ut}")
    print("\n=== 靜態第一筆 ===")
    print(json.dumps(parks[0], ensure_ascii=False, indent=2)[:2000])
    print("\n=== 即時第一筆 ===")
    print(json.dumps(avails[0], ensure_ascii=False, indent=2)[:2000])
    types = {}
    for a in avails:
        for it in a.get("Availabilities") or []:
            types[it.get("SpaceType")] = types.get(it.get("SpaceType"), 0) + 1
    print("\nSpaceType 出現次數：", types, "（請對照 Swagger 說明確認哪個是小汽車）")


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "demo"
    if mode == "inspect":
        inspect()
        return
    parks, avails, ut = fetch_raw(demo=(mode == "demo"))
    df = build_table(parks, avails)
    res = nearby(df)
    pd.set_option("display.width", 250)
    pd.set_option("display.max_rows", None)
    pd.set_option("display.max_colwidth", 60)
    print(f"即時資料更新時間：{ut}　｜　半徑內共 {len(res)} 個停車場")
    print(res[["名稱", "距離_m", "步行_分", "剩餘車位", "狀態", "預估費用"]])
    print("\n=== 收費說明原文（檢查預估費用用）===")
    for i, r in res.iterrows():
        print(f"{i}. {r['名稱']}（{r['CarParkID']}）→ 預估 {r['預估費用']}\n   {r['收費說明']}")


if __name__ == "__main__":
    main()
