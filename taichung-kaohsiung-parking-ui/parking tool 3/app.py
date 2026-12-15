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
import youbike_prediction
import car
import charging_estimate
import ev
import places
import parking_prediction
import kaohsiung_prediction
import recommendations
import travel_time
from common import origin_label

st.set_page_config(page_title="臺中・高雄停車查詢", page_icon="🅿️", layout="wide",
                   initial_sidebar_state="collapsed")

import design
preview = st.query_params.get("preview") == "arena"
st.markdown("""
<style>
    .block-container { max-width: 90rem; padding-top: 3rem; }
    .parking-results { overflow-x: auto; margin-bottom: .75rem; }
    .parking-results table { width: auto; margin: 0; font-size: .875rem; line-height: 1.35; }
    .parking-results th, .parking-results td { padding: .3rem .45rem; text-align: left; vertical-align: middle; }
    .parking-results th { white-space: nowrap; }
    .parking-results td { max-width: 14rem; overflow-wrap: anywhere; }
    .parking-results a { font-weight: 650; }
    .badges {display:flex;flex-wrap:wrap;gap:6px;margin-bottom:10px}
    .reason {background:#ededed;color:#252525;border-radius:6px;font-size:12px;font-weight:600;padding:4px 9px}
    .reason:first-child {background:#202020;color:white}
</style>
""", unsafe_allow_html=True)

def show_results(trip):
    st.session_state["active_trip"] = trip
    st.session_state.pop("focus_id", None)


def edit_trip():
    st.session_state.pop("active_trip", None)


MODES = ["汽車", "電動車", "YouBike"]


def bike_picker():
    return st.selectbox("YouBike 用途", ["借車", "還車"], key="bike_action")


def arrival_picker(now, demo=False):
    manual = st.selectbox("預計抵達時間", ["依路程估算", "指定抵達時間"],
                          index=int(demo), key="demo_timing" if demo else "arrival_mode",
                          disabled=demo)
    if manual == "依路程估算":
        return None
    default = (now + pd.Timedelta(minutes=30)).ceil("5min")
    prefix = "demo" if demo else "arrival"
    date_col, clock_col = st.columns(2)
    day = date_col.date_input("抵達日期", default.date(), min_value=None if demo else now.date(),
                              key=prefix+"_day", format="YYYY/MM/DD")
    clock = clock_col.time_input("抵達時間", default.time(), step=300, key=prefix+"_clock")
    target = pd.Timestamp(datetime.combine(day, clock), tz="Asia/Taipei")
    if not demo and target < now.floor("min"):
        st.warning("請選擇現在或未來的抵達時間。")
        st.stop()
    return target


def departure_location():
    locate = components.declare_component(
        "parking_location", path=str(Path(__file__).resolve().parent / "location_component")
    )
    location = locate(key="trip_geolocation", default=None)
    if not location or location.get("error"):
        return None
    try:
        lat, lon = float(location["lat"]), float(location["lon"])
    except (KeyError, ValueError, TypeError):
        return None
    return (lat, lon) if -90 <= lat <= 90 and -180 <= lon <= 180 else None


current_time = pd.Timestamp.now(tz="Asia/Taipei").floor("s")
trip = st.session_state.get("active_trip")
design.header(preview, results=trip is not None)
if preview:
    trip = dict(city="Kaohsiung", origin="高雄巨蛋", origin_coords=(22.6694,120.302))
elif trip is None:
    with st.container(key="trip_query"):
        st.html('<div class="search-heading">今天想去哪裡？</div>')
        query_filters = st.columns(3 if st.session_state.get("trip_mode") == "YouBike" else 2)
        region, transport = query_filters[:2]
        city = region.selectbox("縣市", list(car.CITIES), format_func=car.CITIES.get, key="parking_city")
        mode = transport.selectbox("交通工具", MODES, key="trip_mode")
        if mode == "YouBike":
            with query_filters[2]:
                bike_picker()
        kh = city == "Kaohsiung"
        if st.session_state.get("search_city") != city:
            st.session_state["search_city"] = city
            for item in ("destination_hits", "searched_query", "parking_review_key"):
                st.session_state.pop(item, None)
        destination, action = st.columns([4,1], vertical_alignment="bottom")
        query = destination.text_input("目的地", key=f"destination_{city}",
            placeholder="輸入地址或景點，例如高雄巨蛋" if kh else "輸入地址或景點，例如勤美誠品綠園道")
        submitted = action.button("搜尋", type="primary", width="stretch")
        if mode != "電動車":
            with st.popover("調整抵達時間", icon=":material/schedule:"):
                target = arrival_picker(current_time)
            if target is not None:
                st.caption(f"預計 {target:%m/%d %H:%M} 抵達（台灣時間）")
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
                    hits = places.search_google(query.strip(), city)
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
        if hits:
            st.caption("選擇目的地，直接查看附近站點")
        for i, hit in enumerate(hits):
            st.button(f"{hit['name']}　·　{hit['address']}", key=f"hit_{st.session_state.get('search_id',0)}_{i}",
                      width="stretch", on_click=show_results,
                      args=(dict(city=city, origin=hit["name"], origin_coords=(hit["lat"], hit["lon"])),))
    st.stop()

city, origin, origin_coords = trip["city"], trip["origin"], trip["origin_coords"]
kh = city == "Kaohsiung"
departure_at = current_time
if not preview:
    for key in ("parking_city", f"destination_{city}"):
        if key in st.session_state:
            st.session_state[key] = st.session_state[key]
if preview:
    st.caption("高雄巨蛋範例 · 即時空位為模擬資料。")
else:
    st.button("← 重新搜尋", on_click=edit_trip)

car_mode = preview or st.session_state.get("trip_mode", "汽車") == "汽車"
bike_mode = not preview and st.session_state.get("trip_mode") == "YouBike"
filters = st.columns(4 if car_mode or bike_mode else 2)
mode = filters[0].selectbox("交通工具", MODES, key="demo_mode" if preview else "trip_mode", disabled=preview)
if mode == "YouBike":
    with filters[1]:
        bike_action = bike_picker()
target_arrival = None
if mode != "電動車":
    with filters[2 if bike_mode else 1]:
        target_arrival = arrival_picker(current_time, preview)
radius = filters[3 if bike_mode else 2 if car_mode else 1].slider("步行距離上限", 100, 1000, 500, 50, format="%d 公尺", key="trip_radius")
hours = filters[3].slider("停留時間", 0.5, 12.0, 2.0, 0.5, format="%.1f 小時", key="trip_hours") if mode=="汽車" else 2.0
ETA_COL = ("目前" if target_arrival is not None else "預計") + ("步行時間" if mode=="YouBike" else "車程")
start_coords = None if preview else departure_location()

label = origin_label(origin)          # 例如「勤美」「新光遠百」
DIST_COL = f"到{label}距離(公尺)"
result_label = {"汽車": "停車場", "電動車": "充電站", "YouBike": "YouBike 站點"}[mode]
heading = f"{label}附近的{result_label}"
def set_priority(picks):
    st.session_state["preference_picks"] = picks


def preference_picker():
    picks = st.session_state.get("preference_picks", ())
    remaining = tuple(item for item in recommendations.CRITERIA if item not in picks)
    complete = len(picks) == 2
    order = picks + remaining
    with st.container(key="preference_bar", horizontal=True, vertical_alignment="center", gap="small"):
        st.markdown("依序點你最在乎的偏好", width="content")
        for rank, item in enumerate(order, 1):
            chosen = complete or item in picks
            st.button(f"{rank}　{item}" if chosen else item,
                      key=f"prefer_{item}", type="primary" if chosen else "secondary",
                      disabled=chosen, on_click=set_priority, args=(picks + (item,),))
        if picks:
            st.button("上一步", key="undo_preference", type="tertiary",
                      on_click=set_priority, args=(picks[:-1],))
            st.button("重選", key="reset_preference", type="tertiary",
                      on_click=set_priority, args=((),))
    return order if complete else ()


st.subheader(heading)
if mode == "汽車":
    priority = preference_picker()
if mode != "汽車":
    if target_arrival is not None:
        st.caption(f"指定抵達時間 {target_arrival:%Y/%m/%d %H:%M}（台灣時間）。即時空位仍顯示目前狀態。")
DEMO = False  # 範例資料只在指令列（python car.py demo 等）使用

# ---------------- 資料載入與 API 呼叫次數控制 ----------------
STATIC_TTL = 24 * 60 * 60


def _now():
    return pd.Timestamp.now(tz="Asia/Taipei").strftime("%H:%M")


@st.cache_data(ttl=STATIC_TTL)
def load_car_static(city):
    return car.fetch_static(demo=DEMO, city=city)


@st.cache_data(ttl=STATIC_TTL)
def load_car_entrances(city):
    return car.fetch_entrances(city)


@st.cache_data(ttl=60)
def load_car_live(city):
    avails, ut = car.fetch_live(demo=DEMO, city=city)
    return avails, ut, _now()


@st.cache_data(ttl=STATIC_TTL)
def load_ev_static(city):
    return ev.fetch_static(demo=DEMO, city=city)


@st.cache_data(ttl=4 * 3600)
def load_ev_connectors(city):
    return ev.fetch_connectors(city)


@st.cache_data(ttl=300)
def load_ev_live(city):
    lives, ut = ev.fetch_live(demo=DEMO, city=city)
    if city == "Kaohsiung" and not DEMO:
        try:
            parking_prediction.save_kh_stations("ev", lives, datetime.now(parking_prediction.TAIPEI))
        except sqlite3.Error:
            st.warning("本次無法儲存高雄歷史站況，即時查詢仍可使用。")
    return lives, ut, _now()


@st.cache_data(ttl=STATIC_TTL)
def load_bike_static(city):
    return bike.fetch_static(demo=DEMO, city=city)


@st.cache_data(ttl=300)
def load_bike_live(city):
    avails, ut = bike.fetch_live(demo=DEMO, city=city)
    if city == "Kaohsiung" and not DEMO:
        try:
            parking_prediction.save_kh_stations("bike", avails, datetime.now(parking_prediction.TAIPEI))
        except sqlite3.Error:
            st.warning("本次無法儲存高雄歷史站況，即時查詢仍可使用。")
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


@st.cache_data(ttl=120, show_spinner=False)
def route_minutes(start, destinations, walking, departure_time=None):
    return travel_time.travel_minutes(start, destinations, walking, departure_time=departure_time)


def arrival_times(results, walking=False, entrances=None):
    points = [
        (entrances or {}).get(row.get("CarParkID"), (float(row["lat"]), float(row["lon"])))
        for _, row in results.iterrows()
    ]
    if start_coords is None:
        if mode != "汽車" and target_arrival is None:
            st.caption("尚未取得定位，先顯示即時資訊。也可以指定抵達時間查看預估。")
        return dict.fromkeys(results.index)
    try:
        live = route_minutes(start_coords, tuple(dict.fromkeys(points)), walking)
    except (requests.RequestException, ValueError):
        st.caption("目前無法取得 Google Maps 路程時間。請確認 Routes API 已啟用且金鑰可用。")
        return dict.fromkeys(results.index)
    if any(point not in live for point in points):
        st.caption("部分地點無法取得車程。指定抵達時間仍可查詢預估空位。" if target_arrival is not None else "部分地點沒有可用的 Google Maps 路線，時間與預估顯示「—」。")
    return dict(zip(results.index, (live.get(point) for point in points)))


def arrival_display(minutes):
    return f"{minutes} 分鐘" if minutes is not None else "—"


def arrival_clock(minutes):
    if target_arrival is not None:
        return target_arrival.strftime("%m/%d %H:%M")
    return (departure_at + pd.Timedelta(minutes=minutes)).strftime("%m/%d %H:%M") if minutes is not None else "—"


def forecast_display(db, park_id, departure, eta, interval=1, *, before=None):
    if eta is None:
        return "未取得路程時間"
    value = parking_prediction.historical_at_arrival(
        db, park_id, departure, eta, interval=interval, before=before
    )
    return str(value) if value is not None else "無對應時間紀錄"


def forecast_offsets(etas):
    # 指定時刻時，路程只供顯示，歷史資料的截止時間仍是現在。
    if target_arrival is None:
        return etas
    minutes = int((target_arrival - current_time.floor("min")).total_seconds() // 60)
    return dict.fromkeys(etas, minutes)


def bike_forecasts(results):
    table = pd.DataFrame(index=results.index)
    etas = arrival_times(results, walking=True)
    table[ETA_COL] = [arrival_display(etas[index]) for index in results.index]
    table["預計抵達時間"] = [arrival_clock(etas[index]) for index in results.index]
    table["可借"] = table["可還"] = ""
    for index, row in results.iterrows():
        eta = etas[index]
        arrival = target_arrival
        if arrival is None and eta is not None:
            arrival = departure_at + pd.Timedelta(minutes=float(eta))
        if not row["營運中"]:
            values = ("暫停營運",) * 2
        elif arrival is None:
            values = ("未取得路程時間",) * 2
        else:
            try:
                prediction = youbike_prediction.forecast(city, row["StationUID"], arrival)
                values = prediction if prediction is not None else ("此站無預測資料",) * 2
            except (OSError, EOFError, ValueError, TypeError):
                values = ("預測暫時無法使用",) * 2
        table.at[index, "可借"], table.at[index, "可還"] = map(str, values)
    return table



def render_parking():
    try:
        if preview:
            parks,avails=design.sample()
        else:
            parks = load_car_static(city)
            avails, ut, fetched_at = load_car_live(city)
    except Exception as e:
        show_error(e)
    df = car.build_table(parks, avails)
    res = car.nearby(df, origin=origin_coords, radius_m=radius, hours=hours, include_no_live=False, defer_fares=True)

    if res.empty:
        st.warning("範圍內沒有提供即時資料的停車場，請加大步行距離上限。")
        return

    try:
        entrances = load_car_entrances(city) if not (DEMO or preview) else {}
    except (requests.RequestException, RuntimeError, ValueError):
        entrances = {}
        st.caption("目前無法載入 TDX 出入口，導航暫用停車場定位。")

    etas = dict.fromkeys(res.index) if preview else arrival_times(res, entrances=entrances)
    arrivals = {i: target_arrival if target_arrival is not None else
                (current_time.floor("min") + pd.Timedelta(minutes=float(eta)) if eta is not None else None)
                for i, eta in etas.items()}
    res = car.apply_fares(res, hours, arrivals)
    if res.empty:
        st.warning("範圍內沒有可確認費用且符合入場條件的停車場，請調整抵達時間或步行距離。")
        return
    etas = {i: etas[i] for i in res.index}
    forecast_minutes = forecast_offsets(etas)
    predictions = {index: ("未取得車程" if eta is None else "缺少歷史資料")
                   for index, eta in forecast_minutes.items()}
    if kh:
        try:
            predictions = kaohsiung_prediction.forecasts(
                res["CarParkID"], departure_at, target_arrival, etas
            )
        except (OSError, EOFError, ValueError):
            predictions = dict.fromkeys(res.index, "無預測資料")
            st.warning("無法讀取高雄預測表，仍可查看即時空位及費用。")

    elif any(value is not None for value in forecast_minutes.values()) and parking_prediction.DATABASE.is_file():
        try:
            with sqlite3.connect(parking_prediction.DATABASE.as_uri() + "?mode=ro", uri=True) as db:
                for index, row in res.iterrows():
                    if forecast_minutes[index] is None:
                        continue
                    predictions[index] = forecast_display(
                        db, row["CarParkID"], departure_at, forecast_minutes[index]
                    )
        except sqlite3.Error:
            st.caption("無法讀取本機歷史資料庫。")

    ranks, reasons = recommendations.parking_recommendations(res, predictions, priority)
    if not ranks:
        st.caption("目前沒有資料完整且抵達預估有空位的停車場，暫無綜合排名。")
    markers = []
    for i, r in res.iterrows():
        reason = "、".join(reasons.get(i, []))
        fee = recommendations.num(r["預估費用"])
        price = "待確認" if fee is None else f"NT$ {fee:.0f}"
        n = recommendations.num(predictions[i])
        forecast = f"{n:.0f} 格" if n is not None else str(predictions[i])
        markers.append(dict(lon=float(r.lon),lat=float(r.lat),park=str(r.CarParkID),
                            title=escape(str(r["名稱"])),
                            subtitle=escape(reason or str(r["地址"] or "一般停車場")),
                            live_label="模擬空位" if preview else "目前空位",
                            live_count=f"{int_or_dash(r['剩餘車位'])} 格",
                            state=escape(str(r["狀態"])),
                            estimate=forecast if n is not None else "—",
                            when_label=escape(arrival_clock(etas[i]) if n is not None else forecast),
                            walk=f"{r['步行_分']:.0f}", distance=f"{r['距離_m']:.0f}",
                            second_label="預估抵達時空位", fact_label=f"停車 {hours:g} 小時", fact_value=price,
                            symbol=str(ranks[i]) if i in ranks else ("★" if reason else "P"),
                            shade=15 if i in ranks else (55 if reason else 98),
                            size=21 if i in ranks else (17 if reason else 14)))
    markers.sort(key=lambda m:m["size"])
    selected = show_map(markers, "parking_map")
    if selected:
        match = res[res.CarParkID.astype(str)==selected]
        if not match.empty:
            i = match.index[0]
            row = match.iloc[0]
            coords = entrances.get(row.CarParkID, (float(row.lat),float(row.lon)))
            when = target_arrival if target_arrival is not None else (
                current_time+pd.Timedelta(minutes=etas[i]) if etas[i] is not None else None)
            parking_details(row,coords,when,next(m for m in markers if m["park"]==selected))


def show_map(markers, key):
    def select_marker():
        selected = st.session_state[key]["selection"]["objects"].get("lots", [])
        if selected:
            st.session_state[key + "_clicked"] = selected[0]["park"]

    lat,lon = origin_coords
    layers = [
        pdk.Layer("ScatterplotLayer",id="destination",data=[dict(lat=lat,lon=lon)],
                  get_position="[lon,lat]",get_radius=9,radius_units=pdk.types.String("pixels"),
                  get_fill_color=[255,255,255],stroked=True,get_line_color=[10,10,10],line_width_min_pixels=4),
        pdk.Layer("ScatterplotLayer",id="lots",data=markers,get_position="[lon,lat]",
                  get_radius="size",radius_units=pdk.types.String("pixels"),get_fill_color="[shade,shade,shade,255]",
                  stroked=True,get_line_color=[255,255,255],line_width_min_pixels=2,pickable=True),
        pdk.Layer("TextLayer",id="symbols",data=markers,get_position="[lon,lat]",
                  get_text="symbol",get_size="size",character_set=pdk.types.String("auto"),get_color=[255,255,255]),
    ]
    deck=pdk.Deck(map_style="light",layers=layers,
        initial_view_state=pdk.ViewState(latitude=lat,longitude=lon,zoom=14.9-math.log2(radius/500)),
        tooltip=design.parking_tooltip(cycling=key == "bike_map", charging=key == "ev_map"))
    if key == "parking_map":
        legend = "★ 單項推薦（距離最近、費用最低或抵達空位最多）　·　1–3 綜合推薦名次"
    elif key == "bike_map":
        legend = f"★ 預估抵達時可{bike_action}的最近站點"
    else:
        legend = "★ 目前有可用充電樁的最近站點"
    st.caption(legend)
    design.follow_marker()
    st.pydeck_chart(deck, key=key, height=560, on_select=select_marker)
    return st.session_state.pop(key + "_clicked", None)


def navigation_buttons(coords, walking=False):
    google,apple=navigation_urls(*coords, walking=walking)
    a,b=st.columns(2)
    a.link_button("Google Maps ↗",google,type="primary",width="stretch")
    b.link_button("Apple 地圖 ↗",apple,width="stretch")

@st.dialog("停車場詳情")
def parking_details(row,coords,when,info):
    design.detail_summary(info, row["地址"])
    if not preview:
        review = places.parking_reviews(((str(row["名稱"]),str(row["地址"] or ""),float(row.lat),float(row.lon)),),car.CITIES[city])[0][0]
        if review and review.get("rating") is not None:
            st.markdown(f"★ {review['rating']:.1f} · [Google 評價]({review['url']})")
    navigation_buttons(coords)
    if row["收費說明"]:
        with st.expander("查看收費方式"):
            st.write(str(row["收費說明"]))
    if kh and when is not None and kaohsiung_prediction.TABLE.exists():
        design.trend(row.CarParkID,when)


def count_text(value, unit):
    number = recommendations.num(value)
    return f"{number:.0f} {unit}" if number is not None else "—"


def show_stations(res, updated, *, cycling):
    forecasts = bike_forecasts(res) if cycling else None
    if cycling:
        id_column = "StationUID"
        metric, unit = ("可借", "台") if bike_action == "借車" else ("可還", "位")
        best = recommendations.bike_choice(res, forecasts[metric], radius)
        if best is not None:
            reason = f"最近可{bike_action}站點"
        elif res["營運中"].any() and (target_arrival is not None or start_coords is not None):
            st.caption(f"範圍內沒有可推薦的{bike_action}站點，請調整抵達時間或步行距離。")
    else:
        id_column = "StationID"
        best = recommendations.ev_choice(res, res["可用充電樁"])
        if best is not None:
            reason = "目前有可用充電樁的最近站點"
        else:
            st.caption("範圍內目前沒有已確認可用的充電樁。")
    markers = []
    for i, r in res.iterrows():
        if cycling:
            f = forecasts.loc[i]
            current = r["可借車輛"] if metric == "可借" else r["可還空位"]
            estimate = count_text(f[metric], unit)
            metrics = dict(live_label="當前" + metric, live_count=count_text(current, unit),
                           second_label="預估抵達時" + metric, estimate=estimate,
                           when_label=escape(str(f[metric] if estimate == "—" else f["預計抵達時間"])))
        else:
            metrics = dict(live_label="當前可用充電樁", live_count=count_text(r["可用充電樁"], "座"),
                           fact_label=r["功率標籤"], fact_value=r["槍額定功率"])
        markers.append(dict(park=str(r[id_column]), lat=float(r.lat), lon=float(r.lon),
                            title=escape(str(r["名稱"])), state=(("" if r["營運中"] else "暫停營運") if cycling else escape(str(r["狀態"]))),
                            subtitle=escape(reason if i == best else r["站點地址"] or result_label),
                            walk=f"{r['步行_分']:.0f}", distance=f"{r['距離_m']:.0f}",
                            symbol="★" if i == best else ("B" if cycling else "E"),
                            shade=15 if i == best else 98, size=19 if i == best else 14, **metrics))
    selected = show_map(sorted(markers, key=lambda m: m["size"]), "bike_map" if cycling else "ev_map")
    for i, marker in zip(res.index, markers):
        if marker["park"] == selected:
            station_details(res.loc[i], marker, forecasts.loc[i] if cycling else None, updated, cycling)
            break


def show_charging_estimate(row):
    st.subheader("充電估算")
    left, right = st.columns(2)
    current = left.number_input("目前電量（%）", 0, 100, 20, key="ev_current_soc")
    target = right.number_input("目標電量（%）", 0, 100, 80, key="ev_target_soc")
    capacity = st.slider("電池容量（kWh）", 40, 100, 60, key="ev_capacity")
    if target < current:
        st.info("請將目標電量設為目前電量以上。")
        return
    powers = row["估算功率"]
    options = [(power, mode) for power, modes in powers.items() for mode in sorted(modes, key=str)]
    def gun_label(option):
        power, mode = option
        return f"{power:g} kW · " + {1: "慢充 AC", 2: "快充 DC"}.get(mode, "類型未提供")
    kw, mode = options[0] if options else (None, None)
    if len(options) > 1:
        kw, mode = st.selectbox("充電槍額定功率", options, format_func=gun_label,
                                key=f"ev_gun_{city}_{row['StationID']}")
    elif options:
        st.caption(gun_label(options[0]))
    kwh, hours, energy_fee, park_fee = charging_estimate.estimate(
        current, target, capacity, kw, {mode}, row["充電費原文"], row["停車費原文"],
        pd.Timestamp.now(tz="Asia/Taipei"))
    duration = "功率未提供"
    if hours is not None:
        h, m = divmod(math.ceil(round(hours*60, 8)), 60)
        duration = f"{h} 小時 {m} 分鐘" if h else f"{m} 分鐘"
    energy_col, time_col = st.columns(2)
    energy_col.metric("需充電量", f"{kwh:.2f} 度")
    time_col.markdown(f"預估充電時間\n\n**{duration}**")
    def money(value):
        return "無法估算" if value is None else f"NT$ {value:,.2f}"
    total = energy_fee + park_fee if energy_fee is not None and park_fee is not None else None
    st.metric("預估總費用", money(total))
    st.caption(f"充電費 {money(energy_fee)}　＋　停車費 {money(park_fee)}")
    st.caption("假設現在開始、充完即離場。時間按額定功率估算，未計充電損耗、車輛限功率及高電量降速。")


@st.dialog("YouBike 站點詳情" if mode == "YouBike" else "充電站詳情")
def station_details(row, marker, f, updated, cycling):
    facts = [(ETA_COL, f[ETA_COL]), ("預計抵達時間", f["預計抵達時間"])] if cycling else []
    if not cycling:
        facts.extend([("樓層", row["樓層"]), ("營業時間", row["營業時間"])])
    design.detail_summary(marker, row["站點地址"], facts)
    navigation_buttons((marker["lat"], marker["lon"]), walking=cycling)
    if not cycling:
        show_charging_estimate(row)
        with st.expander("查看充電費與停車費"):
            st.text("充電費　" + str(row["充電費"]))
            st.text("停車費　" + str(row["停車費"]))
    if updated:
        st.caption(f"站點資料更新於 {updated}")


def render_stations(cycling):
    source = bike if cycling else ev
    try:
        stations = (load_bike_static if cycling else load_ev_static)(city)
        live, updated, _ = (load_bike_live if cycling else load_ev_live)(city)
    except Exception as e:
        show_error(e)
    if cycling:
        table = bike.build_table(stations, live)
    else:
        try:
            connectors = load_ev_connectors(city)
        except (requests.RequestException, RuntimeError, ValueError):
            connectors = []
        table = ev.build_table(stations, live, connectors)
    res = source.nearby(table, origin=origin_coords, radius_m=radius)
    if res.empty:
        st.warning(f"範圍內沒有{result_label}，請加大步行距離上限。")
        return
    if cycling and not res["營運中"].any():
        st.warning("範圍內的站點目前都暫停營運。")
    show_stations(res, updated, cycling=cycling)


if mode == "汽車":
    render_parking()
else:
    render_stations(cycling=mode == "YouBike")
