# 臺中停車查詢

查詢目的地附近的路外停車場、電動車充電站與 YouBike。點結果名稱可開啟導航。另有定時資料收集器可累積歷史快照。

## 啟動

1. 將 `parking tool 3/.env.example` 複製成同目錄的 `.env`，設定 TDX 金鑰與自訂目的地用的 Google Places 金鑰。
2. 執行 `python3 run.py`。缺少套件時，啟動程式會建立專案環境並安裝依賴。

## 收集歷史資料

執行 `python3 collect_parking.py --once` 測試單次抓取，或執行 `python3 collect_parking.py` 收集 24 小時。如果套件裝在專案的虛擬環境，請用 `.venv/bin/python` 執行。輸出在 `parking_snapshots/`。

資料來源為交通部 TDX。自訂地址搜尋使用 Google Places。
