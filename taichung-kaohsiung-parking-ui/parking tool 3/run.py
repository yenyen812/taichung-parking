"""相容原本的 VS Code 啟動方式，轉到專案外層的單一入口。"""

from pathlib import Path
from runpy import run_path

if __name__ == "__main__":
    run_path(str(Path(__file__).resolve().parents[1] / "run.py"), run_name="__main__")
