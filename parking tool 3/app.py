"""
周邊停車資訊（目的地可選）：汽車 / 電動車 / YouBike
執行：在 VS Code 打開 run.py 按 ▶，或 streamlit run app.py
"""
import math
import sqlite3
from datetime import datetime
from pathlib import Path
from html import escape
from urllib.parse import urlencode

import pandas as pd
import pydeck as pdk
import requests
import streamlit as st
import streamlit.components.v1 as components

import bike
import car
import ev
import places
import parking_prediction
import recommendations
import travel_time
from common import origin_label

st.set_page_config(page_title="臺中停車查詢", page_icon="🅿️", layout="wide",
                   initial_sidebar_state="collapsed")

st.title("臺中停車查詢")
st.caption("輸入目的地，查看附近的停車場、充電站或 YouBike。")
st.markdown("""
<style>
    .block-container { max-width: 90rem; padding-top: 3rem; }
    .parking-results { overflow-x: auto; margin-bottom: .75rem; }
    .parking-results table { width: auto; margin: 0; font-size: .875rem; line-height: 1.35; }
    .parking-results th, .parking-results td { padding: .3rem .45rem; text-align: left; vertical-align: middle; }
    .parking-results th { white-space: nowrap; }
    .parking-results td { max-width: 14rem; overflow-wrap: anywhere; }
    .parking-results a { font-weight: 650; }
    .recommend-grid { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:.8rem; margin:.6rem 0 .8rem; }
    .recommend-card { border:1px solid #dce5df; border-top:3px solid #19705B; border-radius:12px; background:#fff; padding:1rem; min-width:0; display:flex; flex-direction:column; gap:.45rem; }
    .recommend-card.most_spaces { border-top-color:#307FA8; }
    .recommend-card.cheapest { border-top-color:#C48B2D; }
    .recommend-title { font-size:.85rem; font-weight:750; color:#52665e; }
    .recommend-name { font-size:1rem; font-weight:750; line-height:1.35; overflow-wrap:anywhere; }
    .recommend-name a { color:#172e29; text-decoration:none; }
    .recommend-name a:hover { text-decoration:underline; }
    .recommend-value { font-size:1.65rem; font-weight:800; color:#19705B; line-height:1.2; }
    .most_spaces .recommend-value { color:#307FA8; }
    .cheapest .recommend-value { color:#A56C1D; }
    .recommend-meta { display:grid; grid-template-columns:1fr 1fr; gap:.4rem .6rem; font-size:.74rem; line-height:1.4; color:#52665e; margin-top:auto; padding-top:.5rem; border-top:1px solid #e6ece8; }
    .recommend-meta b { display:block; color:#172e29; font-size:.8rem; overflow-wrap:anywhere; }
    .recommend-warning { background:#fff3df; color:#8b5208; font-size:.72rem; font-weight:650; align-self:flex-start; padding:.25rem .45rem; border-radius:5px; }
    .recommend-link { font-size:.78rem; font-weight:650; color:#19705B !important; align-self:flex-end; }
    @media (max-width:760px) { .recommend-grid { grid-template-columns:1fr; } }
</style>
""", unsafe_allow_html=True)

with st.container(border=True, key="trip_query"):
    st.subheader("目的地與交通方式")
    mode = st.radio("交通方式", ["汽車", "電動車", "YouBike"], horizontal=True)
    current_time = pd.Timestamp.now(tz="Asia/Taipei").floor("s")
    departure_mode = st.radio("預計出發時間", ["現在出發", "指定日期與時間"], horizontal=True,
                             key="departure_mode")
    departure_at = current_time
    if departure_mode == "指定日期與時間":
        default_departure = (current_time + pd.Timedelta(minutes=30)).ceil("5min")
        date_col, time_col = st.columns(2)
        day = date_col.date_input("出發日期", value=default_departure.date(),
                                 min_value=current_time.date(), key="departure_day", format="YYYY/MM/DD")
        clock = time_col.time_input("出發時間", value=default_departure.time(),
                                    step=300, key="departure_clock")
        departure_at = pd.Timestamp(datetime.combine(day, clock), tz="Asia/Taipei")
        if departure_at < current_time.floor("min"):
            st.warning("請選擇現在或未來的出發日期與時間。")
            st.stop()
        st.caption(f"預計出發：{departure_at:%Y/%m/%d %H:%M}（台灣時間）。"
                   "汽車與電動車將以指定時間的交通狀況估算車程；YouBike 使用步行時間。")
    else:
        st.caption("以現在時間加上 Google 路程時間，估算抵達時的剩餘車位。")
    ETA_COL = "現在出發預計多久" if departure_mode == "現在出發" else "預計車程"
    locate = components.declare_component(
        "parking_location", path=str(Path(__file__).resolve().parent / "location_component")
    )
    st.caption("先取得出發位置。選定目的地後，系統會把這個位置和候選地點座標傳給 Google Routes 估時。")
    location = locate(key="trip_geolocation", default=None)
    if location and "lat" in location and "lon" in location:
        start_coords = float(location["lat"]), float(location["lon"])
        if not (-90 <= start_coords[0] <= 90 and -180 <= start_coords[1] <= 180):
            start_coords = None
        else:
            st.caption("已取得出發位置。")
    else:
        start_coords = None
        if location:
            st.caption("無法取得目前位置。請允許定位後重試。")

    if start_coords is None:
        with st.expander("無法定位時，可輸入實際出發地"):
            with st.form("origin_search"):
                origin_query = st.text_input("出發地地址或景點", placeholder="例如：臺中車站")
                origin_submit = st.form_submit_button("查詢出發地")
            if origin_submit:
                st.session_state["origin_candidates"] = []
                st.session_state["origin_search_id"] = st.session_state.get("origin_search_id", 0) + 1
                if origin_query.strip():
                    try:
                        st.session_state["origin_candidates"] = places.search_google(origin_query.strip())
                    except (requests.RequestException, ValueError):
                        st.error("出發地搜尋失敗，請確認連線或 Google Places 設定。")
                else:
                    st.warning("請輸入出發地。")
            origin_candidates = st.session_state.get("origin_candidates", [])
            if origin_candidates:
                chosen_origin = st.selectbox(
                    "確認出發地", range(len(origin_candidates)), index=None,
                    format_func=lambda index: origin_candidates[index]["name"] + "｜" + origin_candidates[index]["address"],
                    key=f"origin_choice_{st.session_state.get('origin_search_id', 0)}",
                )
                if chosen_origin is not None:
                    candidate = origin_candidates[chosen_origin]
                    start_coords = float(candidate["lat"]), float(candidate["lon"])
                    st.caption("已使用所選出發地計算 Google 路程。")

    # 不用 st.form：form 裡打字不會更新畫面，換地點時舊的搜尋結果會一直留著。
    # 改成文字一改（按 Enter 或點到別處）就用新地點搜尋，按鈕則可以重新搜尋同一個地點。
    with st.container(border=True):
        query = st.text_input("目的地", placeholder="例如：勤美誠品綠園道、臺中市西區公益路 68 號")
        submitted = st.button("搜尋目的地", type="primary")
    if submitted or query.strip() != st.session_state.get("searched_query", ""):
        st.session_state["searched_query"] = query.strip()
        st.session_state["destination_hits"] = []
        # 每次搜尋換一個新的選單 key：只清 session_state 的話，瀏覽器端的選單還會留著上一個地點
        st.session_state["search_id"] = st.session_state.get("search_id", 0) + 1
        if not query.strip():
            if submitted:
                st.warning("請輸入地址或景點名稱。")
        else:
            try:
                hits = places.search_google(query.strip())
                st.session_state["destination_hits"] = hits
                if not hits:
                    st.warning("找不到符合的結果。請試著加上行政區或門牌。")
            except requests.RequestException as error:
                response = error.response
                if response is None:
                    st.error("無法連線到 Google Places，請重試。")
                else:
                    st.error(f"Google Places 搜尋失敗（HTTP {response.status_code}）。請確認 API 已啟用且金鑰可用。")
            except ValueError as error:
                st.error(str(error))
    hits = st.session_state.get("destination_hits", [])
    if not hits:
        st.stop()

    def describe_hit(index):
        hit = hits[index]
        return "｜".join(dict.fromkeys(filter(None, (hit["name"], hit["address"]))))

    selected = st.selectbox("選擇搜尋結果", range(len(hits)), index=None,
                            placeholder="請確認名稱與地址", format_func=describe_hit,
                            key=f"destination_result_{st.session_state.get('search_id', 0)}")
    if selected is None:
        st.stop()
    hit = hits[selected]
    origin = hit["name"]
    origin_coords = (hit["lat"], hit["lon"])

    distance_col, duration_col = st.columns(2) if mode == "汽車" else (st.container(), None)
    radius = distance_col.slider("步行距離上限（公尺）", 100, 1000, 500, 50)
    hours = 2.0
    if duration_col is not None:
        hours = duration_col.slider("預計停留時間（小時）", 0.5, 12.0, 2.0, 0.5,
                                    help="用於估算停車費。")

label = origin_label(origin)          # 例如「勤美」「新光遠百」
DIST_COL = f"到{label}距離(公尺)"
result_label = {"汽車": "停車場", "電動車": "充電站", "YouBike": "YouBike 站點"}[mode]
st.subheader(f"{label}附近的{result_label}")
if departure_mode == "指定日期與時間":
    st.caption(f"出發時間 {departure_at:%Y/%m/%d %H:%M}。即時狀態與推薦仍以目前資料為準；請參考各地點的抵達預估數量。")

DEMO = False  # 範例資料只在指令列（python car.py demo 等）使用

# ---------------- 資料載入與 API 呼叫次數控制 ----------------
# 基本資料（名稱、座標、收費）快取 24 小時；即時資料快取 15 分鐘。
# 不論多少人開網頁、怎麼操作，15 分鐘內每種即時資料只會呼叫 TDX 一次。
# 汽車與電動車共用同一份停車場資料，切換時不會多呼叫。
STATIC_TTL = 24 * 60 * 60
LIVE_TTL = 15 * 60


def _now():
    return pd.Timestamp.now(tz="Asia/Taipei").strftime("%H:%M")


@st.cache_data(ttl=STATIC_TTL)
def load_car_static():
    return car.fetch_static(demo=DEMO)


@st.cache_data(ttl=STATIC_TTL)
def load_car_entrances():
    return car.fetch_entrances()


@st.cache_data(ttl=60)
def load_car_live():
    avails, ut = car.fetch_live(demo=DEMO)
    return avails, ut, _now()


@st.cache_data(ttl=STATIC_TTL)
def load_ev_static():
    return ev.fetch_static(demo=DEMO)


@st.cache_data(ttl=300)
def load_ev_live():
    lives, ut = ev.fetch_live(demo=DEMO)
    return lives, ut, _now()


@st.cache_data(ttl=STATIC_TTL)
def load_bike_static():
    return bike.fetch_static(demo=DEMO)


@st.cache_data(ttl=300)
def load_bike_live():
    avails, ut = bike.fetch_live(demo=DEMO)
    return avails, ut, _now()


def int_or_dash(v):
    return "–" if v is None or pd.isna(v) else str(int(round(v)))


def show_error(e):
    if "401" in str(e) or "找不到 TDX 金鑰" in str(e):
        st.error("TDX 金鑰無法使用。請關掉這個工具，在 VS Code 執行 run.py 重新設定金鑰。")
    else:
        st.error(f"讀取 TDX 資料失敗：{e}")
    st.stop()


def navigation_urls(lat, lon, walking=False):
    destination = f"{lat:.7f},{lon:.7f}"
    google = urlencode({
        "api": 1, "destination": destination,
        "travelmode": "walking" if walking else "driving",
        "dir_action": "navigate",
    })
    apple = urlencode({"daddr": destination, "dirflg": "w" if walking else "d"})
    return f"https://www.google.com/maps/dir/?{google}", f"https://maps.apple.com/?{apple}"


def best_card(badge, name, reason, metrics, lat, lon, walking=False):
    google, apple = navigation_urls(lat, lon, walking)
    url = apple if st.session_state.get("navigation_provider") == "Apple 地圖" else google
    st.markdown(f'<strong>{escape(badge)}：</strong><a href="{escape(url, quote=True)}" target="_blank" rel="noopener noreferrer">{escape(str(name))}</a>', unsafe_allow_html=True)
    st.caption(str(reason))
    st.write(" ｜ ".join(f"{label}：{value}" for label, value, _ in metrics))


def dot_table(show, results, dots, legend, walking=False, entrances=None, reviews=None):
    provider = st.radio("導航地圖", ["Google Maps", "Apple 地圖"], horizontal=True,
                        key="navigation_provider")
    st.caption(f"點地點名稱開啟路線　｜　{legend}")
    table = show.copy()
    table["狀態"] = table["狀態"].map(lambda value: dots.get(value, "⚪"))
    table = table.astype(str).map(escape)
    name_col = table.columns[0]
    for index, row in results.iterrows():
        coordinates = float(row["lat"]), float(row["lon"])
        if entrances is not None:
            coordinates = entrances.get(row["CarParkID"], coordinates)
        lat, lon = coordinates
        if not (math.isfinite(lat) and math.isfinite(lon)):
            continue
        google_url, apple_url = navigation_urls(lat, lon, walking)
        url = google_url if provider == "Google Maps" else apple_url
        name = table.at[index, name_col]
        table.at[index, name_col] = (
            f'<a href="{escape(url, quote=True)}" target="_blank" rel="noopener noreferrer">{name}</a>'
        )

    if reviews is not None:
        st.caption("評分來源：Google Maps。Google 不會逐一驗證評論；點擊評分即可查看詳細評論。")
        for index, review in reviews.items():
            if not review:
                continue
            rating = review.get("rating")
            count = review.get("count")
            label = f"⭐ {rating:.1f}（{count:,} 則）" if rating is not None and count is not None else (
                f"⭐ {rating:.1f}" if rating is not None else "尚無評分"
            )
            table.at[index, "Google 評價"] = (
                f'<a href="{escape(review["url"], quote=True)}" target="_blank" '
                f'rel="noopener noreferrer" title="查看 Google Maps 評論">{escape(label)}</a>'
            )

    html = table.reset_index().to_html(escape=False, justify="left", border=0, index=False)
    st.markdown(f'<div class="parking-results">{html}</div>', unsafe_allow_html=True)


def draw_map(points, legend):
    """
    points：list of dict，每個要有 lon, lat, rank_txt, name, rgb(tuple), info(提示框文字)
    """
    lat0, lon0 = origin_coords
    pts = [{"lon": p["lon"], "lat": p["lat"], "r": p["rgb"][0], "g": p["rgb"][1], "b": p["rgb"][2],
            "rank_txt": p["rank_txt"], "name": p["name"], "info": p["info"]} for p in points]
    origin_pt = [{"lon": lon0, "lat": lat0, "rank_txt": "", "name": origin, "info": "目的地"}]

    dlat = radius / 111320
    dlon = radius / (111320 * math.cos(math.radians(lat0)))
    circle = [[lon0 + dlon * math.cos(math.radians(d)), lat0 + dlat * math.sin(math.radians(d))]
              for d in range(0, 361, 5)]

    layers = [
        pdk.Layer("PolygonLayer", data=[{"polygon": circle}], get_polygon="polygon",
                  get_fill_color="[55, 138, 221, 30]", get_line_color="[55, 138, 221, 220]",
                  line_width_min_pixels=2),
        pdk.Layer("ScatterplotLayer", data=pts, get_position="[lon, lat]",
                  get_fill_color="[r, g, b, 230]", get_radius=12,
                  radius_min_pixels=11, radius_max_pixels=16, pickable=True),
        pdk.Layer("TextLayer", data=pts, get_position="[lon, lat]", get_text="rank_txt",
                  get_size=14, get_color="[255, 255, 255]",
                  get_text_anchor="'middle'", get_alignment_baseline="'center'"),
        pdk.Layer("ScatterplotLayer", data=origin_pt, get_position="[lon, lat]",
                  get_fill_color="[226, 75, 74, 255]", get_radius=10,
                  radius_min_pixels=8, radius_max_pixels=12, pickable=True),
    ]
    st.pydeck_chart(pdk.Deck(
        map_style=None,
        initial_view_state=pdk.ViewState(latitude=lat0, longitude=lon0, zoom=15, pitch=0),
        layers=layers,
        tooltip={"text": "{rank_txt} {name}\n{info}"},
    ))
    st.caption(f"紅點：{origin}；圓點數字＝列表排名（{legend}）；藍色圓圈：步行距離上限的範圍。"
               "滑鼠移到圓點上可看詳細資訊。")


# ---------------- 汽車 / 電動車 ----------------
CAR_DOTS = {"有空位": "🟢", "車位少": "🟠", "已滿": "🔴"}
CAR_RGB = {"有空位": (30, 132, 73), "車位少": (214, 137, 16), "已滿": (192, 57, 43)}


@st.cache_data(ttl=120, show_spinner=False)
def route_minutes(start, destinations, walking, departure_time=None):
    return travel_time.travel_minutes(start, destinations, walking, departure_time=departure_time)


def arrival_times(results, walking=False, entrances=None):
    points = [
        (entrances or {}).get(row.get("CarParkID"), (float(row["lat"]), float(row["lon"])))
        for _, row in results.iterrows()
    ]
    if start_coords is None:
        st.caption("允許瀏覽器定位後，就能計算從目前位置到各地點的時間。可在搜尋框上方重新定位。")
        return dict.fromkeys(results.index)
    try:
        route_departure = None
        if not walking and departure_mode == "指定日期與時間" and departure_at > pd.Timestamp.now(tz="Asia/Taipei") + pd.Timedelta(seconds=30):
            route_departure = departure_at.isoformat()
        live = route_minutes(start_coords, tuple(dict.fromkeys(points)), walking, route_departure)
    except (requests.RequestException, ValueError):
        st.caption("目前無法取得 Google Maps 路程時間。請確認 Routes API 已啟用且金鑰可用。")
        return dict.fromkeys(results.index)
    if any(point not in live for point in points):
        st.caption("部分地點沒有可用的 Google Maps 路線，時間與預估顯示「—」。")
    return dict(zip(results.index, (live.get(point) for point in points)))


def arrival_display(minutes):
    return f"{minutes} 分鐘" if minutes is not None else "—"


def arrival_clock(minutes):
    return (departure_at + pd.Timedelta(minutes=minutes)).strftime("%m/%d %H:%M") if minutes is not None else "—"


def forecast_display(db, park_id, departure, eta, interval=1):
    if eta is None:
        return "未取得車程"
    value = parking_prediction.historical_at_arrival(
        db, park_id, departure, eta, interval=interval
    )
    return str(value) if value is not None else "無對應時間紀錄"


def add_station_forecast(table, results, columns, walking=False):
    etas = arrival_times(results, walking=walking)
    table[ETA_COL] = [arrival_display(etas[index]) for index in results.index]
    table["預計抵達時間"] = [arrival_clock(etas[index]) for index in results.index]
    for name, *_ in columns:
        table[name] = ["未取得車程" if etas[index] is None else "缺少歷史資料"
                       for index in results.index]
    if not any(value is not None for value in etas.values()):
        return
    if not parking_prediction.DATABASE.is_file():
        st.caption("缺少歷史資料庫，暫無預估。")
        return
    try:
        with sqlite3.connect(parking_prediction.DATABASE.as_uri() + "?mode=ro", uri=True) as db:
            for index, row in results.iterrows():
                for name, prefix, id_column in columns:
                    if walking and not row["營運中"]:
                        table.at[index, name] = "暫停營運"
                        continue
                    table.at[index, name] = forecast_display(
                        db, f"{prefix}:{row[id_column]}", departure_at, etas[index], interval=5,
                    )
    except sqlite3.Error:
        st.caption("目前無法讀取本機歷史資料庫。")
    st.caption("Demo：以同站歷史資料中最接近抵達時刻的數量作為參考；同樣接近時取日期較新的紀錄。")


def render_parking_recommendations(results, predictions, etas, entrances):
    picks = recommendations.choices(results, predictions)
    dimensions = (
        ("nearest", "📍 離目的地最近", "距離資料不足"),
        ("most_spaces", "🅿️ 抵達時空位最多", "尚無可比較的抵達預估"),
        ("cheapest", "💰 停車費最便宜", "尚無可比較的費用"),
    )
    provider = st.session_state.get("navigation_provider", "Google Maps")
    st.markdown("### 停車場推薦")
    cards = []
    for key, title, missing in dimensions:
        index = picks[key]
        if index is None:
            cards.append(f'<article class="recommend-card {key}"><div class="recommend-title">{escape(title)}</div><div class="recommend-name">{escape(missing)}</div></article>')
            continue
        row = results.loc[index]
        predicted = recommendations.num(predictions.get(index))
        price = recommendations.num(row["預估費用"])
        distance = recommendations.num(row["距離_m"])
        current = recommendations.num(row["剩餘車位"])
        distance_text = f"{distance:.0f} 公尺" if distance is not None else "—"
        expected_text = f"{predicted:.0f} 格" if predicted is not None else "無資料"
        cost_text = f"{price:.0f} 元" if price is not None else "費用未知"
        current_text = f"{current:.0f} 格" if current is not None else "—"
        lat, lon = entrances.get(row["CarParkID"], (float(row["lat"]), float(row["lon"])))
        google, apple = navigation_urls(lat, lon)
        url = apple if provider == "Apple 地圖" else google
        warning = "預估抵達時無空位" if predicted == 0 else ("目前已滿" if current == 0 else "")
        main_value = {"nearest": distance_text, "most_spaces": expected_text, "cheapest": cost_text}[key]
        details = (("距離", distance_text), ("目前空位", current_text),
                   ("抵達預估", expected_text), (f"停 {hours:g} 小時", cost_text),
                   ("預計抵達", arrival_clock(etas.get(index))))
        details_html = "".join(f'<div>{escape(label)}<b>{escape(value)}</b></div>' for label, value in details)
        warning_html = f'<span class="recommend-warning">{escape(warning)}</span>' if warning else ""
        name = escape(str(row["名稱"]))
        link = escape(url, quote=True)
        cards.append(f'<article class="recommend-card {key}"><div class="recommend-title">{escape(title)}</div><div class="recommend-value">{escape(main_value)}</div><div class="recommend-name"><a href="{link}" target="_blank" rel="noopener noreferrer">{name}</a></div>{warning_html}<div class="recommend-meta">{details_html}</div><a class="recommend-link" href="{link}" target="_blank" rel="noopener noreferrer">開始導航 ↗</a></article>')
    st.markdown('<div class="recommend-grid">' + "".join(cards) + '</div>', unsafe_allow_html=True)
    st.caption("三種推薦獨立比較，最近與最便宜不代表有空位；抵達預估僅比較具有歷史資料的停車場。")


def render_parking():
    try:
        parks = load_car_static()
        avails, ut, fetched_at = load_car_live()
    except Exception as e:
        show_error(e)
    df = car.build_table(parks, avails)
    res = car.nearby(df, origin=origin_coords, radius_m=radius, hours=hours, include_no_live=False)

    st.caption(f"即時資料：{ut}（本工具 {fetched_at} 抓取，查詢快取 1 分鐘）　｜　原點：{origin}")
    if res.empty:
        st.warning("範圍內沒有有即時資料的停車場，請加大步行距離上限。")
        return

    try:
        entrances = load_car_entrances() if not DEMO else {}
    except (requests.RequestException, RuntimeError, ValueError):
        entrances = {}
        st.caption("目前無法載入 TDX 出入口，導航暫用停車場定位。")

    etas = arrival_times(res, entrances=entrances)
    predictions = {index: ("未取得車程" if eta is None else "缺少歷史資料")
                   for index, eta in etas.items()}
    if any(value is not None for value in etas.values()) and parking_prediction.DATABASE.is_file():
        try:
            with sqlite3.connect(parking_prediction.DATABASE.as_uri() + "?mode=ro", uri=True) as db:
                for index, row in res.iterrows():
                    if etas[index] is None:
                        continue
                    predictions[index] = forecast_display(
                        db, row["CarParkID"], departure_at, etas[index]
                    )
        except sqlite3.Error:
            st.caption("無法讀取本機歷史資料庫。")
    render_parking_recommendations(res, predictions, etas, entrances)
    st.caption("Demo：以 Google 預計抵達時刻查找同一停車場的最接近歷史空位（最多相差 5 分鐘）；同樣接近時取日期較新的紀錄。")

    # Keep only the active displayed result in the browser session; no review database.
    review_rows = tuple(
        (str(row["名稱"]), str(row["地址"] or ""), float(row["lat"]), float(row["lon"]))
        for _, row in res.iterrows()
    )
    review_key = (st.session_state.get("search_id"), origin_coords, review_rows)
    if st.session_state.get("parking_review_key") != review_key:
        with st.spinner("正在取得 Google Maps 評價…"):
            st.session_state["parking_review_values"] = places.parking_reviews(review_rows)
            st.session_state["parking_review_key"] = review_key
    review_values = st.session_state["parking_review_values"]
    reviews = {index: item[0] for index, item in zip(res.index, review_values)}
    if any(item[1] for item in review_values):
        st.caption("部分 Google 評價暫時無法取得，停車資訊仍可正常查詢。")
    if any(not review for review in reviews.values()):
        st.caption("無法確認 Google Maps 停車場身分或沒有評價資料時，顯示「—」。")

    show = pd.DataFrame({
        "名稱": res["名稱"],
        "狀態": res["狀態"],
        "剩餘車位": res["剩餘車位"].apply(int_or_dash),
        ETA_COL: [arrival_display(etas[index]) for index in res.index],
        "預計抵達時間": [arrival_clock(etas[index]) for index in res.index],
        "抵達預估空位": [predictions[index] for index in res.index],
        DIST_COL: res["距離_m"].round().astype(int),
        "步行(分鐘)": res["步行_分"].astype(int),
        "預估費用(元)": res["預估費用"].apply(int_or_dash),
        "收費說明": res["收費說明"],
        "Google 評價": "—",
    }, index=res.index)
    dot_table(show, res, CAR_DOTS, "🟢 有空位（10 位以上）　🟠 車位少（1–9 位）　🔴 已滿",
              entrances=entrances, reviews=reviews)

    points = [{
        "lon": float(r["lon"]), "lat": float(r["lat"]), "rank_txt": str(rank), "name": str(r["名稱"]),
        "rgb": CAR_RGB.get(r["狀態"], (127, 140, 141)),
        "info": f"{r['狀態']}｜剩餘 {int_or_dash(r['剩餘車位'])} 位｜距離 {int(r['距離_m'])} 公尺",
    } for rank, r in res.iterrows()]
    draw_map(points, "綠：有空位、橘：車位少、紅：已滿")


# ---------------- 電動車 ----------------
EV_DOTS = {"有空槍": "🟢", "目前無空槍": "🔴", "無即時資料": "⚪"}
EV_RGB = {"有空槍": (30, 132, 73), "目前無空槍": (192, 57, 43), "無即時資料": (127, 140, 141)}


def render_ev():
    try:
        stations = load_ev_static()
        lives, ut, fetched_at = load_ev_live()
    except Exception as e:
        show_error(e)
    res = ev.nearby(ev.build_table(stations, lives), origin=origin_coords, radius_m=radius)

    st.caption(f"充電槍即時狀態：{ut}（本工具 {fetched_at} 抓取，查詢快取 5 分鐘）　｜　原點：{origin}")
    if res.empty:
        st.warning("範圍內沒有充電站，請加大步行距離上限。")
        return

    def speed(r):
        kinds = [k for k, col in (("快充", "快充槍"), ("慢充", "慢充槍")) if r[col]]
        return "、".join(kinds) or "–"

    def spots(r):
        return f"{int_or_dash(r['可用充電樁'])} / {int_or_dash(r['總充電樁'])}"

    ok = res[res["可用充電樁"].fillna(0) > 0]
    if not ok.empty:
        b = ok.iloc[0]
        best_card("建議前往", b["名稱"], f"離目的地最近、而且目前有空的充電車位｜{speed(b)}", [
            ("可用充電車位", f"{int(b['可用充電樁'])} / {int_or_dash(b['總充電樁'])}", "可用 / 共，以充電樁計算"),
            ("步行", f"{b['步行_分']} 分鐘", f"距離 {int(b['距離_m'])} 公尺"),
            ("充電費", b["充電費"], f"停車費：{b['停車費']}"),
        ], float(b["lat"]), float(b["lon"]))
    elif res["有即時資料"].any():
        st.error("範圍內有即時資料的充電站目前都沒有空的充電車位。")
    else:
        st.info("範圍內的充電站都沒有回傳即時狀態，無法確認目前是否有空位；充電樁數量與價格仍可參考。")

    show = pd.DataFrame({
        "充電站": res["名稱"],
        "狀態": res["狀態"],
        "充電車位(可用/總共)": res.apply(spots, axis=1),
        "快充 / 慢充": res.apply(speed, axis=1),
        "充電費": res["充電費"],
        "停車費": res["停車費"],
        DIST_COL: res["距離_m"].round().astype(int),
        "步行(分鐘)": res["步行_分"].astype(int),
    }, index=res.index)
    add_station_forecast(show, res, [
        ("抵達預估可用充電位", "ev", "StationID"),
    ])
    dot_table(show, res, EV_DOTS, "🟢 有空槍　🔴 目前無空槍　⚪ 無即時資料")
    st.caption("充電車位以充電樁計算：一個充電樁可能有一到兩支槍，但同一時間通常只能充一台車。")

    points = [{
        "lon": float(r["lon"]), "lat": float(r["lat"]), "rank_txt": str(rank), "name": str(r["名稱"]),
        "rgb": EV_RGB.get(r["狀態"], (127, 140, 141)),
        "info": (f"{r['狀態']}｜充電車位 {spots(r)}｜{speed(r)}\n"
                 f"充電費 {r['充電費']}｜距離 {int(r['距離_m'])} 公尺"),
    } for rank, r in res.iterrows()]
    draw_map(points, "綠：有空槍、紅：目前無空槍、灰：無即時資料")


# ---------------- YouBike ----------------
BIKE_DOTS = {"正常": "🟢", "車少": "🟠", "位少": "🟠",
             "無車可借": "🔴", "車位已滿": "🔴", "無車無位": "🔴", "暫停營運": "⚪"}
BIKE_RGB = {"正常": (30, 132, 73), "車少": (214, 137, 16), "位少": (214, 137, 16),
            "無車可借": (192, 57, 43), "車位已滿": (192, 57, 43), "無車無位": (192, 57, 43),
            "暫停營運": (127, 140, 141)}


def render_bike():
    try:
        stations = load_bike_static()
        avails, ut, fetched_at = load_bike_live()
    except Exception as e:
        show_error(e)
    res = bike.nearby(bike.build_table(stations, avails), origin=origin_coords, radius_m=radius)

    st.caption(f"即時資料：{ut}（本工具 {fetched_at} 抓取，查詢快取 5 分鐘）　｜　原點：{origin}")
    if res.empty:
        st.warning("範圍內沒有 YouBike 站點，請加大步行距離上限。")
        return

    def rent_txt(r, unit=""):
        """可借車輛總數，後面一律列出一般車與電輔車，例如「8 台（一般 8、電輔 0）」。"""
        total = int_or_dash(r["可借車輛"])
        if total == "–":
            return total
        return f"{total}{unit}（一般 {int_or_dash(r['一般車'])}、電輔 {int_or_dash(r['電輔車'])}）"

    running = res[res["營運中"]]
    if not running.empty:
        b = running.iloc[0]  # 列表已依距離排序，第一個營運中的站就是最近的
        best_card("距離最近站點", b["名稱"], b["站點地址"], [
            ("可借", f"{int_or_dash(b['可借車輛'])} 台",
             f"一般 {int_or_dash(b['一般車'])}、電輔 {int_or_dash(b['電輔車'])}"),
            ("可還空位", f"{int_or_dash(b['可還空位'])} 位", None),
            ("步行", f"{b['步行_分']} 分鐘", f"距離 {int(b['距離_m'])} 公尺"),
        ], float(b["lat"]), float(b["lon"]), walking=True)
    else:
        st.error("範圍內的站點目前都暫停營運。")

    show = pd.DataFrame({
        "站名": res["名稱"],
        "站點地址": res["站點地址"],
        "狀態": res["狀態"],
        "可借車輛": res.apply(rent_txt, axis=1),
        "可還空位": res["可還空位"].apply(int_or_dash),
        DIST_COL: res["距離_m"].round().astype(int),
        "步行(分鐘)": res["步行_分"].astype(int),
    }, index=res.index)
    add_station_forecast(show, res, [
        ("抵達預估可借", "bike_rent", "StationUID"),
        ("抵達預估可還", "bike_return", "StationUID"),
    ], walking=True)
    dot_table(show, res, BIKE_DOTS, f"🟢 正常　🟠 可借車輛或可還空位少於 {bike.LOW}　🔴 無車可借或車位已滿　⚪ 暫停營運", walking=True)

    points = [{
        "lon": float(r["lon"]), "lat": float(r["lat"]), "rank_txt": str(rank), "name": str(r["名稱"]),
        "rgb": BIKE_RGB.get(r["狀態"], (127, 140, 141)),
        "info": (f"{r['狀態']}｜可借 {rent_txt(r, ' 台')}\n"
                 f"可還 {int_or_dash(r['可還空位'])} 位｜距離 {int(r['距離_m'])} 公尺"),
    } for rank, r in res.iterrows()]
    draw_map(points, f"綠：正常、橘：車或位少於 {bike.LOW}、紅：無車可借或車位已滿、灰：暫停營運")


# ---------------- 主畫面 ----------------
tab_result, tab_explain = st.tabs(["查詢結果", "結果怎麼來的"])

with tab_result:
    if mode == "汽車":
        render_parking()
    elif mode == "電動車":
        render_ev()
    else:
        render_bike()

with tab_explain:
    st.markdown(f"""
### 資料來源
- 交通部 TDX 運輸資料流通服務
  - 路外停車場基本資料：`{car.CARPARK_PATH}`
  - 路外停車場出入口：`{car.ENTRANCE_PATH}`（導航使用入口或共用出入口）
  - 路外停車場即時剩餘車位：`{car.AVAIL_PATH}`（以 `CarParkID` 合併）
  - 電動車充電站：`{ev.STATION_PATH}`
  - 充電槍即時狀態：`{ev.LIVE_PATH}`（以 `StationID` 合併）
  - 公共自行車站點：`{bike.STATION_PATH}`
  - 公共自行車即時車位：`{bike.AVAIL_PATH}`（以 `StationUID` 合併）

### 共通計算方式
1. **距離**：採曼哈頓距離（南北方向距離 + 東西方向距離）。市區道路多為棋盤狀，步行只能沿街道轉彎，曼哈頓距離比直線距離更接近實際步行距離。步行時間以每分鐘 80 公尺估算。
2. **列出範圍**：曼哈頓距離在步行距離上限內、而且有即時資料的地點；沒有即時資料的不列出。
3. **排序**：依距離由近到遠。

### 汽車
- 只考慮汽車，排除機車停車場：基本資料標示機車專用（`IsMotorcycle`=1）、名稱有「機車」、收費說明只提到機車、或即時資料沒有小汽車車位，符合任一條就不列入。剩餘車位只計算小汽車車位（`SpaceType`=1），不含機車格。
- 排除全月租（一般訪客無法臨停）的停車場。
- **狀態**：剩餘 0 位為「已滿」，1–9 位為「車位少」，10 位以上為「有空位」。
- **三種推薦**：分別依最短距離、抵達預估空位最高、預估費用最低選出停車場；缺少數據不參與該項比較。
- **預估費用**：從收費文字抓出汽車的每小時 / 每半小時 / 每次（含「每30分鐘」「元/HR」「元/次」等寫法）費率與當日上限，依停留時間計算（不足一單位以一單位計）；有分平假日或時段時，取文字中第一個出現的費率（通常是平日或白天）；部分停車場改用人工整理的費率表。

### 電動車
- 列出範圍內所有充電站（包含沒有即時狀態的，因為充電樁數量與價格仍有參考價值）。
- **充電樁 / 充電槍**：充電站資料的 `ChargingPoints` 與 `Connectors` 數量；`Power` 為 2 計為快充、1 計為慢充（依實際資料：快充 120kW、慢充 7kW）。
- **可用充電槍**：充電槍即時狀態中，`ConnectorStatus` 為 1（可使用）的數量；0 為不可使用。
- **充電費 / 停車費**：充電站資料的 `ChargingRate`、`ParkingRate` 文字，整理成較好讀的格式。
- **建議前往**：距離最近、而且目前有可用充電槍的充電站。

### YouBike
- **可借車輛**：`AvailableRentBikes`，並拆成一般車與電輔車；**可還空位**：`AvailableReturnBikes`。
- **狀態**：暫停營運、無車可借、車位已滿、車少 / 位少（少於 {bike.LOW}）、正常。
- **距離最近站點**：範圍內距離最近、而且營運中的站點，顯示它的可借車輛與可還空位。

### 假設與限制
- 曼哈頓距離假設道路為正南北、正東西的棋盤，實際道路有斜向、巷弄和過馬路等因素，仍與真實步行路線有差距。
- 收費文字格式不一，自動解析可能失準；無法解析者顯示「–」，請以現場公告為準。
- 並非所有停車場都提供即時車位，沒有即時資料的停車場不會出現在列表中，實際可停的停車場可能比列出的多。
- 電動車：不是每個充電站都有回傳即時狀態，沒有的會標示「無即時資料」；充電槍可不可用由業者判斷，抵達時狀態可能已改變。充電費以 TDX 資料為準，實際費用請以現場或業者 App 為準。
- 汽車即時查詢快取 1 分鐘，充電站與 YouBike 快取 5 分鐘。來源本身也可能延遲，抵達時狀態可能已改變。
""")
