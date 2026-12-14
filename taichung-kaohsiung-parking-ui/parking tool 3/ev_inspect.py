"""
檢查 TDX 充電樁 API（一次性工具）
run.py 第一次執行時會自動呼叫這個檔案，不需要單獨執行。
要重新檢查：刪掉 data/ev_inspect.txt，再按 run.py 的 ▶。

會依序呼叫 6 支充電樁 API，每支只抓 3 筆（$top=3），共用掉 6 次 API 呼叫。
每支之間間隔 2 秒，避免觸發 TDX 的頻率限制（429）。
結果會印在終端機，同時存到 data/ev_inspect.txt，把那個檔案傳給 Claude 即可。
（檔案裡沒有金鑰）
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)

import requests  # noqa: E402

import common  # noqa: E402

APIS = [
    ("充電站基本資料", "/v1/EV/Station/City/Taichung"),
    ("充電樁基本資料", "/v1/EV/ChargingPoint/City/Taichung"),
    ("充電槍基本資料", "/v1/EV/Connector/City/Taichung"),
    ("充電槍即時狀態", "/v1/EV/ConnectorLiveStatus/City/Taichung"),
    ("充電槍收費費率", "/v1/EV/ChargingRate/City/Taichung"),
    ("充電站停車費率", "/v1/EV/ParkingRate/City/Taichung"),
]

lines = []


def out(text=""):
    print(text)
    lines.append(text)


def main():
    headers = {"Authorization": f"Bearer {common.get_token()}"}
    for i, (title, path) in enumerate(APIS):
        if i:
            time.sleep(2)  # 每支間隔 2 秒，避免觸發 TDX 頻率限制（429）
        out("=" * 70)
        out(f"{title}　{path}")
        try:
            resp = requests.get(common.API_BASE + path, headers=headers,
                                params={"$top": 3, "$format": "JSON"}, timeout=30)
        except requests.RequestException as e:
            out(f"連線失敗：{type(e).__name__}")
            continue
        out(f"HTTP 狀態：{resp.status_code}")
        if resp.status_code != 200:
            out(resp.text[:300])
            continue
        data = resp.json()
        if isinstance(data, dict):
            out(f"最外層欄位：{list(data.keys())}")
        out(json.dumps(data, ensure_ascii=False, indent=2)[:3000])

    if not any("HTTP 狀態：200" in l for l in lines):
        print("\n這次沒有任何一支成功（可能是被限制呼叫頻率），不存檔，下次按 ▶ 會再檢查一次。")
        return
    os.makedirs("data", exist_ok=True)
    path = os.path.join("data", "ev_inspect.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"\n已存到 {os.path.abspath(path)}，把這個檔案傳給 Claude。")


if __name__ == "__main__":
    main()
