# 臺中與高雄停車查詢

查詢目的地附近的路外停車場、電動車充電站與 YouBike。點選地圖標記可查看詳情與導航。另有定時資料收集器可累積歷史快照。

## 啟動

1. 將 `parking tool 3/.env.example` 複製成同目錄的 `.env`，設定 TDX 金鑰與自訂目的地用的 Google Places 金鑰。
2. 執行 `python3 run.py`。缺少套件時，啟動程式會建立專案環境並安裝依賴。

## 收集歷史資料

執行 `python3 collect_parking.py --once` 測試單次抓取，或執行 `python3 collect_parking.py` 收集 24 小時。如果套件裝在專案的虛擬環境，請用 `.venv/bin/python` 執行。輸出在 `parking_snapshots/`。

資料來源為交通部 TDX。自訂地址搜尋使用 Google Places。

## 抵達時預估空位

在汽車模式點「使用我的位置」。取得 Google 路程時間後，系統會依各場的抵達時間預估空位。Demo 以出發時間加 Google 路程分鐘數，取得抵達時刻，再查同一地點在過往最接近抵達時刻的數量（最多相差 5 分鐘）。如有相同時刻的多日紀錄，優先最近日期。沒有對應資料時顯示原因。

歷史資料庫位在 `parking tool 3/data/parking_history.sqlite3`。可重新匯入舊檔與新收集的 CSV：

```bash
python3 "parking tool 3/parking_prediction.py" parking_snapshots/offstreet_*.csv
```

資料以車場與收集分鐘為索引，重複匯入同一分鐘不會增加筆數。這是少量日期的初版估算，請以現場車位為準。

### YouBike、電動車與出發地

YouBike 顯示抵達時預估可借車數及可還空位。電動車以同一充電樁有至少一支槍可用作為一個可用充電位。兩類歷史快照以 5 分鐘為間隔估算。

頁面開啟時會請求瀏覽器定位，也可按「使用我的位置」重試。允許定位後，系統用 Google Routes 對每個候選地點估算路程。汽車使用車輛入口（若有），電動車使用開車路線，YouBike 使用步行路線。需要在 Google Cloud 為使用的金鑰開通 Routes API。若未定位或查不到路線，所需時間和抵達預估會顯示「—」。

可匯入同樣由收集器產出的站點快照：

```bash
python3 "parking tool 3/parking_prediction.py" --stations parking_snapshots/youbike_*.csv parking_snapshots/ev_connectors_*.csv
```

## Google Maps 停車場評價

汽車查詢結果會顯示 Google 星級與評論總數；點擊評價即可開啟該停車場的 Google Maps 評論，點擊名稱仍會導航。使用既有 Google Places API (New) 金鑰，透過名稱、地址與座標比對，無法確認匹配時顯示「—」。僅即時查詢本次顯示的停車場，不下載詳細評論或寫入歷史資料庫。評價查詢可能產生額外 Google Places API 費用。

## 抵達時間與停車推薦

可指定台灣時間的抵達日期與時刻，或使用目前位置估算到各停車場的車程。結果頁可依序點選步行距離、停車費、抵達空位，選完兩項後自動補上第三項。「上一步」可修改順序，「重選」恢復等權。

臺中及高雄共用 `recommendations.parking_recommendations`。預估抵達時為零格的停車場保留一般 P 標記，不參與任何推薦。缺少空位預估時仍可比較距離與費用。

汽車優先推薦抵達時預估至少 4 格的停車場。綜合推薦先在 Pareto 前緣中排出 4 格以上的場地，再以 1～3 格的場地補足最多三名。各組內依 TOPSIS 分數排序。單項推薦也優先比較預估至少 4 格且該項資料有效的場地，沒有時才沿用原單項規則。

- 地圖數字 1 至 3 表示綜合名次。只比較三項資料完整且抵達預估有空位的停車場。先以 Pareto 篩選，再於前緣內做 Min-Max 正規化，使用曼哈頓距離 TOPSIS 排序。完成偏好排序後依順位給予 3、2、1 的權重，未完成時等權。不足三場不補位。
- 星號表示只獲單項推薦。距離最近、預估費用最低、抵達空位最多各自評選，兼具多項推薦的停車場會在浮卡和詳情顯示原因。

### 高雄汽車抵達預估

高雄汽車查詢依台灣時間，按指定抵達時刻或目前時間加上各停車場車程，查詢 MLP V2 小客車每週預估。18:30 到 18:34 使用 18:30 的預估。未收錄的停車場不參與空位比較。預估依歷史容量換算，可能與當日容量不同。

部署時一併保留 `parking tool 3/data/kaohsiung_v2.json.gz`。網站使用 Python 標準函式庫讀取，無需安裝 PyTorch。重新訓練後，在有 pandas 與 pyarrow 的環境從專案根目錄執行以下指令更新預估表。

```sh
python3 "parking tool 3/kaohsiung_prediction.py" ../parking_v2/weekly.parquet
```

### 高雄充電站與 YouBike

正式查詢選「高雄市」後可選電動車或 YouBike。高雄巨蛋範例只展示汽車。查詢會使用高雄 TDX 站點資料與即時狀態。站點快取 24 小時，即時資料快取 5 分鐘。取得新站況時會將全市站點數量存入 `parking tool 3/data/kh_stations.sqlite3`，不記錄使用者位置。預估需要出發地及同站相近時段的歷史紀錄。

若需連續蒐集，從本專案根目錄執行 `python3 collect_parking.py --city Kaohsiung --hours 24`。每五分鐘收集一次，直接更新高雄站況資料庫並保存 CSV。未指定縣市時沿用臺中收集流程。
