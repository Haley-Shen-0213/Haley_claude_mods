# 路徑： collector\cockpit\agy_usage.py
# agy（Antigravity CLI）帳號額度：官方 `agy usage --json` 是本機指令（輸出的用量是 0 個 token、0 回合：不呼叫模型、不開對話），
# 印出各模型群組的每週與 5 小時額度（remaining_fraction＝剩餘比例、reset_time＝重置時間）。
# 這裡在背景執行它、解析 JSON 並寫進共用快取的 agy 欄位；已用比例＝1−remaining_fraction。
# 不讀取、不使用任何登入憑證：連線與驗證都由 agy 自己處理。實測 2～6 秒，所以一律在背景執行，最多每 5 分鐘一次。
# agy 自己每次執行都會在它的日誌資料夾留一份日誌（實測約 20 KB）；本工具不碰那些檔案。
# 與 usage_fetch.py（Claude 的 /usage）各自用自己的鎖檔與時間戳，兩邊互不阻擋；找不到 agy、逾時、輸出解析不了或沒登入時，
# 都不寫入額度數字（只記下嘗試時間，避免每次狀態列更新都去敲一次），也不影響其他用量。
import json
import os
import re
import shutil
import subprocess
import sys

from . import common, usage

REFRESH_EVERY = 300  # 秒：快取（或上一次嘗試）超過這麼久才重抓；失敗時也照這個間隔重試
LOCK_STALE = 90      # 秒：鎖檔超過這麼久，視為上一次抓到一半就中止了
RUN_TIMEOUT = 45
LOCK_PATH = os.path.join(common.DATA_DIR, "agy-usage-refresh.lock")
# agy 給的視窗名稱：5h 是 5 小時、weekly 是每週；之後出現別的寫法（例如 3h、2d）也盡量換成分鐘數，換不出來就只留原文
_NAMED_WINDOWS = {"weekly": 10080, "daily": 1440}
_WINDOW = re.compile(r"^(\d+(?:\.\d+)?)\s*([mhd])$")
_UNIT_MINUTES = {"m": 1, "h": 60, "d": 1440}


def window_minutes(text):
    """「5h」→ 300、「weekly」→ 10080；認不得的寫法回傳 None。"""
    t = str(text or "").strip().lower()
    if t in _NAMED_WINDOWS:
        return _NAMED_WINDOWS[t]
    m = _WINDOW.match(t)
    if not m:
        return None
    minutes = float(m.group(1)) * _UNIT_MINUTES[m.group(2)]
    return int(minutes) if minutes.is_integer() else minutes


def _load_json(text):
    """agy 的輸出整份是一個 JSON；萬一前後多了雜訊行，退而取第一個「{」到最後一個「}」。"""
    text = (text or "").strip()
    for candidate in (text, text[text.find("{"):text.rfind("}") + 1] if "{" in text else ""):
        try:
            doc = json.loads(candidate)
        except ValueError:
            continue
        return doc if isinstance(doc, dict) else None
    return None


def _fraction(value):
    """remaining_fraction 要是 0～1 的數字；差一點點（浮點誤差）夾回範圍，差很多就當作壞資料。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value != value or value < -0.01 or value > 1.01:
        return None
    return min(1.0, max(0.0, float(value)))


def parse_usage_json(text):
    """解析 `agy usage --json` 的輸出：command.data.groups[].buckets[]。
    回傳 {"groups": [{"name", "windows": [{"id", "window", "windowMinutes", "used", "resetsAt"}]}]}；
    一個可用的視窗都沒有（沒登入、格式改了、不是 JSON）回傳 None。used 是已用百分比＝(1−remaining_fraction)×100。"""
    doc = _load_json(text)
    command = doc.get("command") if doc else None
    data = command.get("data") if isinstance(command, dict) else None
    raw_groups = data.get("groups") if isinstance(data, dict) else None
    if not isinstance(raw_groups, list):
        return None
    groups = []
    for g in raw_groups:
        buckets = g.get("buckets") if isinstance(g, dict) else None
        if not isinstance(buckets, list):
            continue
        windows = []
        for b in buckets:
            remaining = _fraction(b.get("remaining_fraction")) if isinstance(b, dict) else None
            if remaining is None:
                continue
            minutes = window_minutes(b.get("window"))
            windows.append({"id": str(b.get("id") or b.get("window") or ""), "window": str(b.get("window") or ""),
                            "windowMinutes": minutes, "used": round((1 - remaining) * 100, 2),
                            "resetsAt": common.iso_to_epoch(b.get("reset_time"))})
        if windows:
            windows.sort(key=lambda w: (w["windowMinutes"] is None, w["windowMinutes"] or 0))
            groups.append({"name": str(g.get("name") or ""), "windows": windows})
    return {"groups": groups} if groups else None


def fetch(now_ts=None):
    """執行官方 agy usage 並寫進快取；成功回傳解析結果，失敗（找不到 agy、逾時、結束碼不是 0、解析不了）回傳 None 且不寫入。"""
    now_ts = now_ts or common.now()
    agy = shutil.which("agy")
    if not agy:
        return None
    os.makedirs(common.DATA_DIR, exist_ok=True)
    try:
        # 在中性的資料夾執行：不受任何專案的設定影響
        p = subprocess.run([agy, "usage", "--json"], cwd=common.DATA_DIR, stdin=subprocess.DEVNULL, capture_output=True,
                           timeout=RUN_TIMEOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None
    if p.returncode != 0:
        return None
    parsed = parse_usage_json(p.stdout.decode("utf-8", "replace"))
    if not parsed:
        return None
    usage.record_agy(parsed, now_ts)
    return parsed


def due(now_ts):
    cur = (common.read_json(usage.USAGE_PATH, {}) or {}).get("agy") or {}
    return now_ts - max(cur.get("seenAt") or 0, cur.get("tryAt") or 0) > REFRESH_EVERY


def _lock_is_fresh(now_ts):
    try:
        return now_ts - os.path.getmtime(LOCK_PATH) <= LOCK_STALE
    except OSError:
        return False


def maybe_spawn(now_ts):
    """該重抓時，在背景啟動一個獨立程序去抓；呼叫端（狀態列、面板）不等它，下一輪就讀得到新數字。
    沒裝 agy 就連程序都不啟動（也不寫任何東西）。"""
    if not due(now_ts) or _lock_is_fresh(now_ts) or not shutil.which("agy"):
        return False
    cli = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "cockpit_cli.py")
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        subprocess.Popen([sys.executable, "-X", "utf8", "-B", cli, "agy-usage-refresh"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags, close_fds=True)
    except OSError:
        return False
    return True


def run_refresh():
    """背景程序的進入點：搶鎖（同時只有一個在抓）、記下嘗試時間、抓取、放鎖。"""
    if not shutil.which("agy"):
        return
    now_ts = common.now()
    os.makedirs(common.DATA_DIR, exist_ok=True)
    if _lock_is_fresh(now_ts):
        return
    try:
        os.remove(LOCK_PATH)  # 過期的鎖
    except OSError:
        pass
    try:
        fd = os.open(LOCK_PATH, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except OSError:
        return
    os.close(fd)
    try:
        usage.mark_agy_try(now_ts)
        fetch(now_ts)
    finally:
        try:
            os.remove(LOCK_PATH)
        except OSError:
            pass
