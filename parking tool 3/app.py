"""
周邊停車資訊（目的地可選）：汽車 / 電動車 / YouBike
執行：在 VS Code 打開 run.py 按 ▶，或 streamlit run app.py
"""
import math
from html import escape
from urllib.parse import urlencode

import pandas as pd
import pydeck as pdk
import requests
import streamlit as st

import bike
import car
import ev
import places
from common import origin_label

st.set_page_config(page_title="臺中停車查詢", page_icon="🅿️", layout="wide",
                   initial_sidebar_state="collapsed")

st.markdown("""
<style>
    .block-container { max-width: 76rem; padding-top: 2.75rem; padding-bottom: 3rem; }
    .parking-hero {
        background: linear-gradient(115deg, #102c29 20%, #17453d 72%, #215a4a);
        border: 1px solid #286052;
        border-radius: 1.25rem;
        padding: clamp(1.25rem, 3.5vw, 2.75rem);
        margin-bottom: .6rem;
        color: #f4fbf7;
    }
    .parking-hero h1 {
        color: inherit; margin: 0; padding: 0;
        font-size: clamp(1.75rem, 4vw, 2.8rem); line-height: 1.2; letter-spacing: -.035em;
    }
    .parking-hero p { margin: .6rem 0 0; color: #d0e7df; font-size: 1rem; }
    .st-key-trip_query { border-radius: 1rem; }
    .st-key-trip_query [role="radiogroup"] { flex-wrap: wrap; }
    .parking-results { overflow-x: auto; margin-bottom: .75rem; }
    .parking-results table { width: auto; margin: 0; font-size: .875rem; line-height: 1.35; }
    .parking-results th, .parking-results td {
        padding: .3rem .45rem;
        text-align: left;
        vertical-align: middle;
    }
    .parking-results th { white-space: nowrap; }
    .parking-results td { max-width: 14rem; overflow-wrap: anywhere; }
    .parking-results td:first-of-type { min-width: 8rem; }
    .parking-results a { font-weight: 650; }
</style>
<header class="parking-hero">
    <h1>臺中停車查詢</h1>
    <p>輸入目的地，查看附近的停車場、充電站或 YouBike。</p>
</header>
""", unsafe_allow_html=True)

with st.container(border=True, key="trip_query"):
    st.subheader("目的地與交通方式")
    mode = st.radio("交通方式", ["汽車", "電動車", "YouBike"], horizontal=True)
    with st.form("destination_search"):
        query = st.text_input("目的地", placeholder="例如：勤美誠品綠園道、臺中市西區公益路 68 號")
        submitted = st.form_submit_button("搜尋目的地", type="primary")
    if submitted:
        st.session_state["destination_hits"] = []
        st.session_state.pop("destination_result", None)
        if not query.strip():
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
                            key="destination_result")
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


@st.cache_data(ttl=LIVE_TTL)
def load_car_live():
    avails, ut = car.fetch_live(demo=DEMO)
    return avails, ut, _now()


@st.cache_data(ttl=STATIC_TTL)
def load_ev_static():
    return ev.fetch_static(demo=DEMO)


@st.cache_data(ttl=LIVE_TTL)
def load_ev_live():
    lives, ut = ev.fetch_live(demo=DEMO)
    return lives, ut, _now()


@st.cache_data(ttl=STATIC_TTL)
def load_bike_static():
    return bike.fetch_static(demo=DEMO)


@st.cache_data(ttl=LIVE_TTL)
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


def dot_table(show, results, dots, legend, walking=False, entrances=None):
    provider = st.radio("導航地圖", ["Google Maps", "Apple 地圖"], horizontal=True,
                        key="navigation_provider")
    if "標記" in show.columns:
        with st.container(border=True):
            st.markdown("**圖示說明**")
            st.markdown("📍 最近　　💰 預估最便宜　　⚡ 有充電樁")
            st.caption("以本次查詢結果比較，並列皆標示。費用依停留時間估算，充電樁依停車場基本資料。")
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

    html = table.to_html(escape=False, justify="left", border=0)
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


def parking_notes(results):
    nearest = results["距離_m"].min()
    cheapest = results["預估費用"].min()
    return pd.Series({
        index: " ".join(
            label for label, matches in (
                ("📍", row["距離_m"] == nearest),
                ("💰", pd.notna(row["預估費用"]) and row["預估費用"] == cheapest),
                ("⚡", row["有充電"]),
            ) if matches
        ) or "—"
        for index, row in results.iterrows()
    })


def render_parking():
    try:
        parks = load_car_static()
        avails, ut, fetched_at = load_car_live()
    except Exception as e:
        show_error(e)
    df = car.build_table(parks, avails)
    res = car.nearby(df, origin=origin_coords, radius_m=radius, hours=hours, include_no_live=False)

    st.caption(f"即時資料：{ut}（本工具 {fetched_at} 抓取，每 15 分鐘更新一次）　｜　原點：{origin}")
    if res.empty:
        st.warning("範圍內沒有有即時資料的停車場，請加大步行距離上限。")
        return

    best = res[res["建議"] != ""]
    if not best.empty:
        b = best.iloc[0]
        cost_txt = f"停 {hours} 小時約 {int(b['預估費用'])} 元" if pd.notna(b["預估費用"]) else "費用請看收費說明"
        st.success(f"**建議前往：{b['名稱']}**　剩餘 {int(b['剩餘車位'])} 位｜距離 {int(b['距離_m'])} 公尺｜"
                   f"步行約 {b['步行_分']} 分鐘｜{cost_txt}")
    else:
        st.error("範圍內目前沒有確定有空位的停車場。")

    show = pd.DataFrame({
        "名稱": res["名稱"],
        "標記": parking_notes(res),
        "狀態": res["狀態"],
        "剩餘車位": res["剩餘車位"].apply(int_or_dash),
        DIST_COL: res["距離_m"].round().astype(int),
        "步行(分鐘)": res["步行_分"].astype(int),
        "預估費用(元)": res["預估費用"].apply(int_or_dash),
        "收費說明": res["收費說明"],
    }, index=res.index)
    try:
        entrances = load_car_entrances() if not DEMO else {}
    except (requests.RequestException, RuntimeError, ValueError):
        entrances = {}
        st.caption("目前無法載入 TDX 出入口，導航暫用停車場定位。")
    dot_table(show, res, CAR_DOTS, "🟢 有空位（10 位以上）　🟠 車位少（1–9 位）　🔴 已滿",
              entrances=entrances)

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

    st.caption(f"充電槍即時狀態：{ut}（本工具 {fetched_at} 抓取，每 15 分鐘更新一次）　｜　原點：{origin}")
    if res.empty:
        st.warning("範圍內沒有充電站，請加大步行距離上限。")
        return

    ok = res[res["可用充電槍"].fillna(0) > 0]
    if not ok.empty:
        b = ok.iloc[0]
        st.success(f"**建議前往：{b['名稱']}**　可用充電槍 {int(b['可用充電槍'])} 支"
                   f"（共 {int_or_dash(b['充電槍'])} 支）｜充電費 {b['充電費']}｜"
                   f"距離 {int(b['距離_m'])} 公尺｜步行約 {b['步行_分']} 分鐘")
    elif res["有即時資料"].any():
        st.error("範圍內有即時資料的充電站目前都沒有空槍。")
    else:
        st.info("範圍內的充電站都沒有回傳即時狀態，無法確認目前是否有空槍；充電樁數量與價格仍可參考。")

    def gun_txt(r):
        n = int_or_dash(r["充電槍"])
        detail = []
        if r["快充槍"]:
            detail.append(f"快充 {int(r['快充槍'])}")
        if r["慢充槍"]:
            detail.append(f"慢充 {int(r['慢充槍'])}")
        return f"{n}（{'、'.join(detail)}）" if detail else n

    show = pd.DataFrame({
        "充電站": res["名稱"],
        "狀態": res["狀態"],
        "充電樁": res["充電樁"].apply(int_or_dash),
        "充電槍": res.apply(gun_txt, axis=1),
        "可用充電槍": res["可用充電槍"].apply(int_or_dash),
        "充電費": res["充電費"],
        "停車費": res["停車費"],
        DIST_COL: res["距離_m"].round().astype(int),
        "步行(分鐘)": res["步行_分"].astype(int),
    }, index=res.index)
    dot_table(show, res, EV_DOTS, "🟢 有空槍　🔴 目前無空槍　⚪ 無即時資料")

    points = [{
        "lon": float(r["lon"]), "lat": float(r["lat"]), "rank_txt": str(rank), "name": str(r["名稱"]),
        "rgb": EV_RGB.get(r["狀態"], (127, 140, 141)),
        "info": (f"{r['狀態']}｜充電樁 {int_or_dash(r['充電樁'])}、可用充電槍 {int_or_dash(r['可用充電槍'])}\n"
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

    st.caption(f"即時資料：{ut}（本工具 {fetched_at} 抓取，每 15 分鐘更新一次）　｜　原點：{origin}")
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
        st.success(f"**距離最近站點：{b['名稱']}**　可借 {rent_txt(b, ' 台')}｜"
                   f"可還 {int_or_dash(b['可還空位'])} 位｜距離 {int(b['距離_m'])} 公尺｜"
                   f"步行約 {b['步行_分']} 分鐘")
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
- **建議前往**：距離最近、而且目前還有空位的停車場。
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
- 為節省 API 呼叫次數，即時資料每 15 分鐘更新一次，畫面上的數字最多可能是 15 分鐘前的；抵達時也可能已改變。
""")
