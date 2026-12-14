"""
共用工具：TDX 認證、API 呼叫、距離計算、原點設定
汽車 / 電動車 / YouBike 都會用到這個檔案。
"""
import math
import os
import time

import requests

# ---------------------------------------------------------------
# 原點（之後可改成讓使用者從觀光景點清單選）
# 座標請自行在 Google Maps 上確認後微調
# ---------------------------------------------------------------
# 要加新的目的地：在 ORIGINS 加一行「名稱: (緯度, 經度)」，
# 再到 ORIGIN_LABELS 加一行「名稱: 標題用的簡稱」（沒加就用原名稱）。
ORIGINS = {
    "勤美誠品綠園道": (24.1508, 120.6634),
    "新光三越/大遠百": (24.1649, 120.6447),  # 兩棟相鄰，取中間點
    "台中火車站": (24.1370, 120.6868),
    "逢甲商圈": (24.1750, 120.6460),  # 文華路、逢甲路、福星路一帶的中心（估計值）
}
ORIGIN_LABELS = {
    "勤美誠品綠園道": "勤美",
    "新光三越/大遠百": "新光遠百",
    "台中火車站": "台中火車站",
    "逢甲商圈": "逢甲商圈",
}
DEFAULT_ORIGIN = "勤美誠品綠園道"


def origin_label(name):
    """標題、欄名用的簡稱，例如「勤美誠品綠園道」→「勤美」。"""
    return ORIGIN_LABELS.get(name, name)

TOKEN_URL = "https://tdx.transportdata.tw/auth/realms/TDXConnect/protocol/openid-connect/token"
API_BASE = "https://tdx.transportdata.tw/api/basic"

_token_cache = {"token": None, "expire_at": 0}


ENV_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")


def _load_dotenv():
    """讀取同資料夾的 .env（格式：KEY=VALUE），已存在的環境變數不會被覆蓋。"""
    path = ENV_PATH
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


_load_dotenv()


def get_token():
    """用 Client ID / Secret 換 access token，並快取到過期前一分鐘。"""
    if _token_cache["token"] and time.time() < _token_cache["expire_at"] - 60:
        return _token_cache["token"]

    client_id = os.environ.get("TDX_CLIENT_ID")
    client_secret = os.environ.get("TDX_CLIENT_SECRET")
    if not client_id or not client_secret:
        raise RuntimeError("找不到 TDX 金鑰：請在 .env 檔案填入 TDX_CLIENT_ID 與 TDX_CLIENT_SECRET")

    resp = requests.post(
        TOKEN_URL,
        data={
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret,
        },
        timeout=15,
    )
    resp.raise_for_status()
    data = resp.json()
    _token_cache["token"] = data["access_token"]
    _token_cache["expire_at"] = time.time() + data.get("expires_in", 86400)
    return _token_cache["token"]


def check_credentials(client_id, client_secret):
    """測試金鑰能不能換到 token。回傳 (成功與否, 說明文字)，不會印出 Secret。"""
    client_id, client_secret = (client_id or "").strip(), (client_secret or "").strip()
    if not client_id or not client_secret:
        return False, "Client Id 和 Client Secret 都要填。"
    try:
        resp = requests.post(TOKEN_URL, data={
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret,
        }, timeout=15)
    except requests.RequestException as e:
        return False, f"連不到 TDX，請檢查網路。（{type(e).__name__}）"
    if resp.status_code == 200:
        return True, "金鑰可以使用。"
    if resp.status_code in (400, 401):
        return False, (f"TDX 不接受這組金鑰（{resp.status_code}）。"
                       f"請確認是最新的 Client Secret，前後沒有多餘空白。"
                       f"（目前 Secret 長度 {len(client_secret)}，正常是 36）")
    return False, f"TDX 回應異常（{resp.status_code}），請稍後再試。"


def save_credentials(client_id, client_secret):
    """把金鑰寫入 .env，並更新目前程式的環境變數與 token 快取。"""
    client_id, client_secret = client_id.strip(), client_secret.strip()
    with open(ENV_PATH, "w", encoding="utf-8") as f:
        f.write("# TDX「資料存取金鑰」，由 run.py 自動寫入。不要上傳到 GitHub。\n")
        f.write(f"TDX_CLIENT_ID={client_id}\n")
        f.write(f"TDX_CLIENT_SECRET={client_secret}\n")
    os.environ["TDX_CLIENT_ID"] = client_id
    os.environ["TDX_CLIENT_SECRET"] = client_secret
    _token_cache["token"] = None
    _token_cache["expire_at"] = 0


def tdx_get(path, params=None, retries=3):
    """
    呼叫 TDX API，回傳 JSON。
    path 例如 "/v1/Parking/OffStreet/CarPark/City/Taichung"
    遇到 429（呼叫太頻繁）會等一下再重試。
    """
    params = dict(params or {})
    params.setdefault("$format", "JSON")
    headers = {
        "Authorization": f"Bearer {get_token()}",
        "Accept-Encoding": "gzip",
    }
    for attempt in range(retries):
        resp = requests.get(API_BASE + path, headers=headers, params=params, timeout=30)
        if resp.status_code == 429:
            time.sleep(2 * (attempt + 1))
            continue
        resp.raise_for_status()
        return resp.json()
    resp.raise_for_status()


def haversine_m(lat1, lon1, lat2, lon2):
    """兩點間的直線距離（公尺）。注意：不是實際步行距離。"""
    r = 6371000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def manhattan_m(lat1, lon1, lat2, lon2):
    """
    曼哈頓距離（公尺）＝ 南北方向距離 + 東西方向距離。
    市區道路多為棋盤狀，走路只能沿街道轉彎，比直線距離更接近實際步行距離。
    """
    m_per_deg_lat = 111320
    m_per_deg_lon = 111320 * math.cos(math.radians((lat1 + lat2) / 2))
    return abs(lat2 - lat1) * m_per_deg_lat + abs(lon2 - lon1) * m_per_deg_lon


def walking_minutes(distance_m, speed_m_per_min=80):
    """以每分鐘 80 公尺估算步行時間（假設，報告要寫）。"""
    return distance_m / speed_m_per_min


def normalize(values, reverse=False):
    """把一串數字正規化到 0~1；reverse=True 表示數字越小分數越高。"""
    vals = [v for v in values if v is not None]
    if not vals:
        return [0.0 for _ in values]
    lo, hi = min(vals), max(vals)
    out = []
    for v in values:
        if v is None:
            out.append(0.0)
        elif hi == lo:
            out.append(1.0)
        else:
            s = (v - lo) / (hi - lo)
            out.append(1 - s if reverse else s)
    return out


def station_path(path, city):
    if city not in ("Taichung", "Kaohsiung"):
        raise ValueError("不支援的站點縣市")
    return path.rsplit("/", 1)[0] + "/" + city
