"""啟動臺中停車查詢。執行 python3 run.py，或用 VS Code 的 Run Python File。"""

import importlib.util
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import venv
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP_DIR = ROOT / "parking tool 3"
HOST = "127.0.0.1"
DEPENDENCIES = ("streamlit", "requests", "pandas", "pydeck")


def project_python():
    if all(importlib.util.find_spec(name) is not None for name in DEPENDENCIES):
        return sys.executable

    environment = ROOT / ".venv"
    executable = environment / "bin" / "python"
    if not executable.exists():
        print("建立停車專案的 Python 環境…", flush=True)
        venv.EnvBuilder(with_pip=True).create(environment)

    check = subprocess.run(
        [str(executable), "-c", "import streamlit, requests, pandas, pydeck"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    if check.returncode:
        print("首次啟動，正在安裝停車工具所需套件…", flush=True)
        subprocess.run(
            [str(executable), "-m", "pip", "install", "-r", str(APP_DIR / "requirements.txt")],
            check=True,
        )
    return str(executable)


def available_port():
    for port in range(8501, 8511):
        with socket.socket() as server:
            try:
                server.bind((HOST, port))
            except OSError:
                continue
            return port
    raise RuntimeError("8501 到 8510 都在使用中，請先關閉不需要的本機服務。")


def open_when_ready(process, url):
    deadline = time.monotonic() + 25
    while process.poll() is None and time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url + "/_stcore/health", timeout=1) as response:
                ready = response.read().strip() == b"ok"
        except (urllib.error.URLError, TimeoutError):
            ready = False
        if ready:
            print(f"停車工具已啟動。瀏覽器網址 {url}", flush=True)
            webbrowser.open(url)
            return
        time.sleep(0.3)


def main():
    executable = project_python()
    port = available_port()
    url = f"http://{HOST}:{port}"
    print(f"正在啟動停車工具，網址 {url}", flush=True)
    with subprocess.Popen(
        [executable, "-m", "streamlit", "run", "app.py",
         "--server.address", HOST, "--server.port", str(port),
         "--server.headless", "true", "--browser.gatherUsageStats", "false"],
        cwd=APP_DIR,
    ) as process:
        try:
            open_when_ready(process, url)
            return process.wait()
        except KeyboardInterrupt:
            if process.poll() is None:
                process.terminate()
            return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"啟動失敗，請查看終端機訊息。{error}") from None
