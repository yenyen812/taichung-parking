# 臺中停車查詢

查詢目的地附近的路外停車場、電動車充電站與 YouBike。點結果名稱可開啟導航。另有定時資料收集器可累積歷史快照。

## 啟動

1. 此 Demo 已附 API 金鑰設定；若金鑰失效，請自行更新 `parking tool 3/.env` 與 `parking tool 3/.env.routes`。
2. 執行 `python3 run.py`。缺少套件時，啟動程式會建立專案環境並安裝依賴。

## 收集歷史資料

執行 `python3 collect_parking.py --once` 測試單次抓取，或執行 `python3 collect_parking.py` 收集 24 小時。如果套件裝在專案的虛擬環境，請用 `.venv/bin/python` 執行。輸出在 `parking_snapshots/`。

資料來源為交通部 TDX。自訂地址搜尋使用 Google Places。

## 抵達時預估空位

在汽車模式點「使用我的位置」。取得 Google 路程時間後，系統會依各場的抵達時間預估空位。Demo 以出發時間加 Google 路程分鐘數，取得抵達時刻，再查同一地點在過往最接近抵達時刻的數量（最多相差 5 分鐘）。如有相同時刻的多日紀錄，優先最近日期。沒有對應資料時顯示原因。

首次啟動會自動解壓附帶的歷史資料庫（`parking_history.demo.gz`），還原成 `parking tool 3/data/parking_history.sqlite3`。可重新匯入舊檔與新收集的 CSV：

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

## 指定未來出發時間

在頁面上方選「指定日期與時間」，設定台灣時間的出發日期與時間。汽車與電動車將把未來出發時間傳給 Google Routes 估算車程，YouBike 使用步行時間；系統逐筆以出發時間加預計車程計算抵達時間，並依同一地點最接近抵達時刻（容許相差 5 分鐘）的歷史資料顯示預估數量。即時資料仍為目前狀態，預估不保證實際有空位。

## 三種停車推薦
汽車查詢結果上方分別顯示離目的地最近、抵達預估空位最多、預估停車費最便宜三種推薦。三項獨立比較，允許同一停車場出現在多項推薦；不明的費用或歷史預估不列入該項比較，零車位會明確標示。導航沿用停車場出入口及所選地圖平台。
