"""
目的地：從 TDX 景點清單選，或輸入名稱自動找座標

找座標的順序：
  1. 先在 TDX 台中的景點、旅館、餐廳名稱裡比對（不用額外申請服務）
  2. 比對不到，改查 OpenStreetMap（Nominatim，免費、不用金鑰），
     搜尋範圍限制在台中
"""
import json
import math
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from urllib.parse import urlencode, urlparse
import os
import sys
import time

import requests

from common import ORIGINS, DEFAULT_ORIGIN, tdx_get

CITY = "Taichung"
HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLE_DIR = os.path.join(HERE, "data", "sample")
CACHE_DIR = os.path.join(HERE, "data", "cache")
CACHE_HOURS = 24

# TDX 觀光資料：每種資料的路徑、名稱欄位、本機快取檔名
TOURISM = {
    "景點": ("/v2/Tourism/ScenicSpot/Taichung", "ScenicSpotName", "tourism_scenicspot.json"),
    "旅館": ("/v2/Tourism/Hotel/Taichung", "HotelName", "tourism_hotel.json"),
    "餐廳": ("/v2/Tourism/Restaurant/Taichung", "RestaurantName", "tourism_restaurant.json"),
}

# 台中市大致範圍（經度 西、東；緯度 南、北），用來限制搜尋與檢查結果
TAICHUNG_BBOX = (120.45, 121.45, 23.99, 24.45)

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
NOMINATIM_HEADERS = {"User-Agent": "taichung-parking-term-project/1.0 (student project)"}
GEOCODE_CACHE = os.path.join(CACHE_DIR, "geocode_cache.json")
_last_osm_call = [0.0]


# ---------------------------------------------------------------
# TDX 觀光資料
# ---------------------------------------------------------------
def in_taichung(lat, lon):
    w, e, s, n = TAICHUNG_BBOX
    return s <= lat <= n and w <= lon <= e


def fetch_tourism(kind, demo=False, force=False):
    """
    回傳 [{"name","address","lat","lon","source"}, ...]。
    下載一次後存在 data/cache/，24 小時內不再呼叫 TDX。
    只要名稱、座標、地址三個欄位（$select），減少下載的資料量。
    """
    path, name_key, cache_name = TOURISM[kind]
    cache = os.path.join(CACHE_DIR, cache_name)
    if demo:
        sample = os.path.join(SAMPLE_DIR, cache_name)
        if not os.path.exists(sample):
            return []
        with open(sample, encoding="utf-8") as f:
            data = json.load(f)
    elif (not force and os.path.exists(cache)
          and time.time() - os.path.getmtime(cache) < CACHE_HOURS * 3600):
        with open(cache, encoding="utf-8") as f:
            data = json.load(f)
    else:
        data = tdx_get(path, params={"$select": f"{name_key},Position,Address"})
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(cache, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)

    items = data if isinstance(data, list) else next((v for v in data.values() if isinstance(v, list)), [])
    out, seen = [], set()
    for it in items:
        name = (it.get(name_key) or "").strip()
        pos = it.get("Position") or {}
        try:
            lat, lon = float(pos.get("PositionLat")), float(pos.get("PositionLon"))
        except (TypeError, ValueError):
            continue
        if not name or not in_taichung(lat, lon) or name in seen:
            continue
        seen.add(name)
        out.append({"name": name, "address": it.get("Address") or "", "lat": lat, "lon": lon,
                    "source": f"TDX{kind}"})
    return out


def scenic_options(demo=False):
    """景點下拉選單：勤美誠品綠園道放第一個，其他依名稱排序。"""
    lat0, lon0 = ORIGINS[DEFAULT_ORIGIN]
    first = {"name": DEFAULT_ORIGIN, "address": "", "lat": lat0, "lon": lon0, "source": "預設"}
    spots = sorted((s for s in fetch_tourism("景點", demo) if s["name"] != DEFAULT_ORIGIN),
                   key=lambda s: s["name"])
    return [first] + spots


# ---------------------------------------------------------------
# 名稱搜尋
# ---------------------------------------------------------------
def _norm(s):
    return (s or "").replace(" ", "").replace("　", "").replace("臺", "台").lower()


def search_tdx(query, demo=False, limit=10):
    """在 TDX 景點 / 旅館 / 餐廳名稱中比對。完全相同 > 開頭相同 > 包含，名稱短的優先。"""
    q = _norm(query)
    if not q:
        return []
    hits = []
    for kind in TOURISM:
        for p in fetch_tourism(kind, demo):
            n = _norm(p["name"])
            if q not in n:
                continue
            score = 0 if n == q else (1 if n.startswith(q) else 2)
            hits.append((score, len(n), p))
    hits.sort(key=lambda h: (h[0], h[1]))
    return [h[2] for h in hits[:limit]]


def _load_geocode_cache():
    if os.path.exists(GEOCODE_CACHE):
        with open(GEOCODE_CACHE, encoding="utf-8") as f:
            return json.load(f)
    return {}


def search_osm(query, limit=5):
    """OpenStreetMap Nominatim，範圍限制在台中。查過的名稱存在本機，不重複查詢。"""
    q = query.strip()
    if not q:
        return []
    cache = _load_geocode_cache()
    if q in cache:
        return cache[q]

    wait = 1.1 - (time.time() - _last_osm_call[0])  # Nominatim 規定每秒最多 1 次
    if wait > 0:
        time.sleep(wait)
    w, e, s, n = TAICHUNG_BBOX
    resp = requests.get(NOMINATIM_URL, headers=NOMINATIM_HEADERS, timeout=15, params={
        "q": q, "format": "jsonv2", "limit": limit, "countrycodes": "tw",
        "viewbox": f"{w},{n},{e},{s}", "bounded": 1, "accept-language": "zh-TW",
    })
    _last_osm_call[0] = time.time()
    resp.raise_for_status()

    out = []
    for r in resp.json():
        lat, lon = float(r["lat"]), float(r["lon"])
        if not in_taichung(lat, lon):
            continue
        name = r.get("name") or r.get("display_name", "").split(",")[0]
        out.append({"name": name or q, "address": r.get("display_name", ""),
                    "lat": lat, "lon": lon, "source": "OpenStreetMap"})

    cache[q] = out
    os.makedirs(CACHE_DIR, exist_ok=True)
    with open(GEOCODE_CACHE, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False)
    return out


def google_places_key():
    """優先使用本專案金鑰，再沿用同層 Downloads 的 DTISI 專案設定。"""
    key = os.getenv("GOOGLE_MAPS_API_KEY", "").strip()
    if key:
        return key
    path = os.path.join(HERE, "..", "..", "DTISI project", ".env")
    if os.path.isfile(path):
        with open(path, encoding="utf-8-sig") as file:
            for line in file:
                name, _, value = line.strip().removeprefix("export ").partition("=")
                if name.strip() == "GOOGLE_MAPS_API_KEY":
                    return value.strip().strip('"').strip("'")
    return ""


def search_google(query, city="Taichung", *, departure=False):
    """用 DTISI 的 Google Places Text Search，把地址或景點轉成候選座標。"""
    key = google_places_key()
    if not key:
        raise ValueError("請在停車專案或 DTISI 專案的 .env 設定 GOOGLE_MAPS_API_KEY。")
    west, east, south, north = (120.0, 121.1, 22.4, 23.5) if city == "Kaohsiung" else TAICHUNG_BBOX
    response = requests.post(
        "https://places.googleapis.com/v1/places:searchText",
        headers={
            "X-Goog-Api-Key": key,
            "X-Goog-FieldMask": "places.displayName,places.formattedAddress,places.location",
        },
        json={
            "textQuery": query,
            "languageCode": "zh-TW",
            "regionCode": "TW",
            "pageSize": 5,
            "locationBias": {"rectangle": {
                "low": {"latitude": south, "longitude": west},
                "high": {"latitude": north, "longitude": east},
            }},
        },
        timeout=20,
    )
    response.raise_for_status()
    hits = []
    for hit in response.json().get("places", []):
        location = hit.get("location", {})
        lat, lon = location.get("latitude"), location.get("longitude")
        if lat is None or lon is None:
            continue
        if not departure and not (south <= lat <= north and west <= lon <= east):
            continue
        if not departure and city == "Kaohsiung" and "高雄" not in hit.get("formattedAddress", ""):
            continue
        hits.append({
            "name": hit.get("displayName", {}).get("text") or query,
            "address": hit.get("formattedAddress", ""),
            "lat": lat,
            "lon": lon,
        })
    return hits



def parking_search_name(name):
    """Remove the TDX administrative prefix and its trailing P code."""
    name = re.sub(r"^[^-]+區-(?:民營|交通局|觀旅局|公有|科博館)-", "", name.strip())
    return re.sub(r"(?<=[\w\u4e00-\u9fff])P$", "", name, flags=re.IGNORECASE)


def _parking_name_key(name):
    name = unicodedata.normalize("NFKC", parking_search_name(name)).lower()
    name = name.replace("台", "臺").replace("臺中市", "").replace("臺中", "").replace("高雄市", "")
    name = re.sub(r"(停車場|停車塔|停車站|parking|嘟嘟房)", "", name)
    name = re.sub(r"(地下|立體|平面)$", "", name)
    return re.sub(r"[^\w\u4e00-\u9fff]", "", name)


def _address_key(address):
    address = unicodedata.normalize("NFKC", str(address)).replace("台", "臺")
    address = re.sub(r"^\d{3,6}", "", address.strip())
    address = re.sub(r"^(?:臺中市|高雄市)[^區]+區", "", address)
    match = re.search(r"(.+?\d+(?:[-之]\d+)?號)", address)
    return re.sub(r"\s+", "", match.group(1)) if match else ""


def _distance_m(lat, lon, other_lat, other_lon):
    return math.hypot((lat - other_lat) * 111195,
                      (lon - other_lon) * 111195 * math.cos(math.radians(lat)))


def _match_parking(name, address, lat, lon, candidates):
    """Conservatively match a parking listing; leave ambiguous matches blank."""
    target = _parking_name_key(name)
    if not target:
        return None
    address_key = _address_key(address)
    matches = []
    for place in candidates:
        location = place.get("location", {})
        try:
            distance = _distance_m(lat, lon, float(location["latitude"]), float(location["longitude"]))
        except (KeyError, TypeError, ValueError):
            continue
        label = place.get("displayName", {}).get("text", "")
        if "parking" not in place.get("types", []) and not re.search(r"停車|parking", label, re.I):
            continue
        if place.get("businessStatus") == "CLOSED_PERMANENTLY":
            continue
        key = _parking_name_key(label)
        if not key or distance > 180:
            continue
        similarity = SequenceMatcher(None, target, key).ratio()
        same_address = bool(address_key and address_key == _address_key(place.get("formattedAddress", "")))
        if target == key:
            confidence = 3
        elif min(len(target), len(key)) >= 3 and (target in key or key in target) and distance <= 100 and (same_address or similarity >= .85):
            confidence = 2
        elif same_address and distance <= 100 and similarity >= .70:
            confidence = 1
        else:
            continue
        matches.append((confidence, similarity, distance, place))
    if not matches:
        return None
    matches.sort(key=lambda item: (-item[0], -item[1], item[2]))
    best = matches[0]
    if len(matches) > 1:
        second = matches[1]
        if best[0] == second[0] and abs(best[1] - second[1]) < .08 and abs(best[2] - second[2]) < 35:
            return None
    return best[3]


def parking_review(name, address, lat, lon, city_name="臺中市"):
    """Read aggregate review metrics only, not individual reviews."""
    key = google_places_key()
    if not key:
        raise ValueError("缺少 Google Places API 金鑰")
    query = f"{parking_search_name(name)} 停車場 {address or city_name}"
    response = requests.post(
        "https://places.googleapis.com/v1/places:searchText",
        headers={"X-Goog-Api-Key": key,
                 "X-Goog-FieldMask": "places.id,places.displayName,places.formattedAddress,"
                 "places.location,places.types,places.businessStatus,places.rating,"
                 "places.userRatingCount,places.googleMapsLinks"},
        json={"textQuery": query, "languageCode": "zh-TW", "regionCode": "TW", "pageSize": 5,
              "locationBias": {"circle": {"center": {"latitude": lat, "longitude": lon}, "radius": 300.0}}},
        timeout=12,
    )
    response.raise_for_status()
    hit = _match_parking(name, address, lat, lon, response.json().get("places", []))
    if not hit:
        return None
    url = (hit.get("googleMapsLinks") or {}).get("reviewsUri", "")
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in ("www.google.com", "maps.google.com"):
        if not hit.get("id"):
            return None
        url = "https://www.google.com/maps/search/?" + urlencode({
            "api": 1, "query": hit.get("displayName", {}).get("text") or parking_search_name(name),
            "query_place_id": hit["id"],
        })
    return {"rating": hit.get("rating"), "count": hit.get("userRatingCount"), "url": url}


def parking_reviews(rows, city_name="臺中市"):
    """Query only the parking lots shown in the active result, with bounded concurrency."""
    def lookup(row):
        try:
            return parking_review(*row, city_name=city_name), False
        except (requests.RequestException, ValueError):
            return None, True

    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(lookup, rows))


def search(query, demo=False):
    """先找 TDX；找不到再找 OpenStreetMap（demo 模式不查 OpenStreetMap）。"""
    hits = search_tdx(query, demo)
    if hits or demo:
        return hits
    return search_osm(query)


if __name__ == "__main__":
    q = sys.argv[1] if len(sys.argv) > 1 else "勤美"
    demo = len(sys.argv) > 2 and sys.argv[2] == "demo"
    for p in search(q, demo):
        print(f"{p['source']:>12}  {p['name']}  ({p['lat']:.5f}, {p['lon']:.5f})  {p['address']}")
