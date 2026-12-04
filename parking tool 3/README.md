# 勤美周邊停車決策工具

**決策問題**：今天要去勤美誠品，依我的交通方式、停留時間和可接受的步行距離，應該先去哪個停車點？

目前完成：汽車、電動車、YouBike。

## 檔案結構

```
common.py               共用：TDX token、API 呼叫、距離計算、原點座標、正規化
car.py                  汽車：抓資料 → 合併 → 篩選 → 估費用 → 排序
ev.py                   電動車：充電站 + 充電槍即時狀態、充電費 / 停車費
ev_inspect.py           第一次執行 run.py 時自動檢查充電樁 API（不用單獨執行）
bike.py                 YouBike：站點 + 即時可借 / 可還
app.py                  Streamlit 介面
run.py                  一鍵啟動：檢查/設定金鑰 → 打開介面
data/fares_manual.csv   人工整理的費率（優先於自動解析）
data/sample/            範例假資料（沒有金鑰時測試用）
```

## 最簡單的用法

在 VS Code 打開 `run.py`，按右上角 ▶。第一次會跳出視窗請你貼上 TDX 金鑰，測試成功後自動存檔並打開工具。

## 用指令執行

```bash
pip install -r requirements.txt

# 1. 先用範例資料確認程式能跑
python car.py demo

# 2. 設定 TDX 金鑰：把 .env.example 複製成 .env，填入 Client Id / Secret

# 3. 看真實資料的欄位，確認 CAR_SPACE_TYPE
python car.py inspect

# 4. 跑真實資料
python car.py live

# 5. 開介面
streamlit run app.py
```

金鑰只放在 .env，不要寫進程式碼。.gitignore 已經排除 .env，不會被 commit 到 GitHub。

## 三種交通方式的資料

| | 汽車 | 電動車 | YouBike |
|---|---|---|---|
| 基本資料 | `/v1/Parking/OffStreet/CarPark/City/Taichung` | `/v1/EV/Station/City/Taichung` | `/v2/Bike/Station/City/Taichung` |
| 即時資料 | `/v1/Parking/OffStreet/ParkingAvailability/City/Taichung` | `/v1/EV/ConnectorLiveStatus/City/Taichung` | `/v2/Bike/Availability/City/Taichung` |
| 合併鍵 | CarParkID | StationID | StationUID |
| 顯示 | 剩餘車位、預估費用 | 充電樁 / 充電槍數、可用充電槍、充電費、停車費 | 可借（一般 / 電輔）、可還空位 |

指令列測試：`python car.py demo`、`python ev.py demo`、`python bike.py demo`（不會呼叫 API）；
`python bike.py inspect` 檢查 YouBike 真實資料欄位。


## 自訂目的地

在首頁的「目的地」直接輸入臺中地址或景點，按「搜尋目的地」後確認候選結果。汽車、電動車與 YouBike 皆使用所選地點的座標查詢周邊資訊。

搜尋使用 Google Places Text Search。金鑰讀取順序為系統環境變數、此專案的 `.env`、Downloads 內相鄰的 `DTISI project/.env`。使用的欄位是 `GOOGLE_MAPS_API_KEY`。已設定原本 DTISI 專案的金鑰即可沿用。TDX 即時資料仍使用停車專案既有的 TDX 金鑰。

## 一鍵啟動

從外層 `parking tool 4` 執行 `python3 run.py`，或在 VS Code 開啟外層 `run.py` 後按 Run Python File。內層原有的 `run.py` 同樣會轉到這個入口。首次缺少套件時會連網安裝至外層 `.venv`。請將 TDX 金鑰保留在內層專案既有的 `.env`。

程式會在服務就緒後開啟瀏覽器。8501 若已在使用中，會用下一個可用埠。按 Ctrl+C 可關閉這次啟動的服務。
