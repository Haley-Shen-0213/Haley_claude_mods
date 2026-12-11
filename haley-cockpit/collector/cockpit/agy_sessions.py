# 路徑： collector\cockpit\agy_sessions.py
# agy（Antigravity CLI）session 收集：找出終端機裡的 agy.exe，對應到它開著的對話，讀對話摘要資料庫判斷執行中或閒置。
#
# 程序與對話的對應（agy 的命令列不含對話 id，以下兩項證據互相印證）：
# 1. 日誌：每個 agy 程序在 ~\.gemini\antigravity-cli\log\ 寫一份 cli-<本機啟動時間>.log，前幾行有
#    「Starting language server process with pid <pid>」，建立或接續對話時寫「Created conversation <id>」、
#    「Streaming conversation <id>」，開工作區時寫「Initializing CLI store manager for workspace <路徑>」。
#    以「檔名時間與程序啟動時間相差 15 秒內，而且日誌裡的 pid 相同」找到該程序的日誌，取最後一個對話 id。
#    只比對這幾種固定格式的行，其他內容不擷取。
# 2. 鎖檔：agy 對開著的對話鎖住 presence\<id>.lock（Windows 位元組範圍鎖）。用來核對第 1 項：
#    日誌對到的對話沒被鎖住，就當作對應失敗；日誌對應不到的程序只剩一個、沒人認領的被鎖對話也只剩一個時，才用排除法配對。
#    實測（agy 1.5.29，2 個 agy.exe）：兩個程序由日誌對到的對話，正好是 15 個鎖檔裡被鎖住的那 2 個。
#
# 鎖檔探測不干擾 agy：只用讀取權限開檔（允許別人讀、寫、刪除），讀 1 個位元組後立刻關閉，自己不上任何鎖。
# 檔案被別的程序以位元組範圍鎖鎖住時，讀取會回 ERROR_LOCK_VIOLATION（33），沒被鎖時讀到 0 個位元組；
# 因為不取得鎖，agy 自己取得或釋放鎖都不會因此失敗。
#
# 狀態：對話摘要資料庫（conversation_summaries.db，唯讀開啟）的 status 為 RUNNING 是執行中、IDLE 是閒置；
# 執行中但 last_modified_time 超過停滯門檻沒有更新就是停滯。找不到 agy 資料夾、資料庫打不開或被鎖、欄位改名時，
# 只略過 agy（回傳空清單），總覽照常輸出。
import ctypes
import glob
import json
import os
import re
import sqlite3
import time
import urllib.parse

from . import common
from .codex_sessions import SHELLS

AGY_DIR = os.path.join(common.HOME, ".gemini", "antigravity-cli")
CACHE_VERSION = 1
MATCH_WINDOW = 15  # 秒：日誌檔名時間（本機時間，到秒）與程序啟動時間的容許差距；實測相同秒
PID_SCAN_LINES = 50  # pid 那一行實測在第 1 或第 3 行
COLUMNS = ("conversation_id", "title", "status", "last_modified_time", "last_user_input_time", "workspace_uris")
RUNNING = "CASCADE_RUN_STATUS_RUNNING"
IDLE = "CASCADE_RUN_STATUS_IDLE"

_LOG_NAME = re.compile(r"^cli-(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})(\d{2})\.log$")
_ID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_ID_ONLY = re.compile(rf"^{_ID}$")
_PID_LINE = re.compile(rb"Starting language server process with pid (\d+)")
_CONV_LINE = re.compile(rb"\] (?:Created|Streaming) conversation (" + _ID.encode() + rb")\b")
_WS_LINE = re.compile(rb"\] Initializing CLI store manager for workspace (.+?)\s*$")

_ERROR_LOCK_VIOLATION = 33
_k32 = None
if os.name == "nt":
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                 wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    _k32.CreateFileW.restype = wintypes.HANDLE
    _k32.ReadFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    _k32.ReadFile.restype = wintypes.BOOL
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.CloseHandle.restype = wintypes.BOOL
_INVALID = ctypes.c_void_p(-1).value
_FILE_READ_DATA = 0x0001
_SHARE_ALL = 0x0001 | 0x0002 | 0x0004  # 允許別人讀、寫、刪除
_OPEN_EXISTING = 3


def cli_processes(procs):
    """終端機裡的 agy：agy.exe 且祖先鏈上有 shell（與 Codex 同一個判斷）。"""
    out = []
    for pid in procs.find("agy.exe"):
        chain = procs.chain(pid)
        exes = [(procs.exe(p) or "").lower() for p in chain[1:]]
        if SHELLS.intersection(exes):
            out.append((pid, chain))
    return out


def _log_time(path):
    m = _LOG_NAME.match(os.path.basename(path))
    if not m:
        return None
    y, mo, d, h, mi, s = (int(x) for x in m.groups())
    return time.mktime((y, mo, d, h, mi, s, 0, 0, -1))  # 檔名是本機時間


def _new_log_state(path):
    return {"v": CACHE_VERSION, "path": path, "offset": 0, "lines": 0, "pid": None, "conv": None, "cwd": None}


def analyze_log(path):
    """增量解析日誌：只認 pid、對話 id、工作區三種固定格式的行。"""
    cache_path = os.path.join(common.CACHE_DIR, f"agy-log-{os.path.basename(path)}.json")
    st = common.read_json(cache_path)
    if not isinstance(st, dict) or st.get("v") != CACHE_VERSION or st.get("path") != path:
        st = _new_log_state(path)
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            if size < st["offset"]:
                st = _new_log_state(path)
            f.seek(st["offset"])
            data = f.read(max(0, size - st["offset"]))
    except OSError:
        return st
    end = data.rfind(b"\n")
    data = data[:end + 1] if end >= 0 else b""
    if not data:
        return st
    for raw in data.split(b"\n")[:-1]:
        st["lines"] += 1
        if st["pid"] is None and st["lines"] <= PID_SCAN_LINES:
            m = _PID_LINE.search(raw)
            if m:
                st["pid"] = int(m.group(1))
                continue
        m = _CONV_LINE.search(raw)
        if m:
            st["conv"] = m.group(1).decode("ascii")
            continue
        if st["cwd"] is None:
            m = _WS_LINE.search(raw)
            if m:
                st["cwd"] = m.group(1).decode("utf-8", "replace")
    st["offset"] += len(data)
    common.write_json_atomic(cache_path, st)
    return st


def log_for(pid, created):
    """這個程序的日誌解析結果：檔名時間與啟動時間相差 MATCH_WINDOW 內、日誌裡的 pid 相同；找不到回傳 None。"""
    best = None
    for path in glob.glob(os.path.join(AGY_DIR, "log", "cli-*.log")):
        t = _log_time(path)
        if t is None or abs(t - created) > MATCH_WINDOW:
            continue
        st = analyze_log(path)
        if st.get("pid") == pid and (best is None or abs(t - created) < best[0]):
            best = (abs(t - created), st)
    return best[1] if best else None


def lock_held(conv_id):
    """presence\\<id>.lock 是否被鎖住：True 被鎖、False 沒被鎖、None 判斷不了（非 Windows、檔案不在、打不開）。
    只開檔讀 1 個位元組、不上鎖（見檔頭說明）。"""
    if _k32 is None or not _ID_ONLY.match(conv_id or ""):
        return None
    path = os.path.join(AGY_DIR, "presence", f"{conv_id}.lock")
    handle = _k32.CreateFileW(path, _FILE_READ_DATA, _SHARE_ALL, None, _OPEN_EXISTING, 0, None)
    if not handle or handle == _INVALID:
        return None
    try:
        buf = ctypes.create_string_buffer(1)
        got = wintypes.DWORD(0)
        if _k32.ReadFile(handle, buf, 1, ctypes.byref(got), None):
            return False
        return True if ctypes.get_last_error() == _ERROR_LOCK_VIOLATION else None
    finally:
        _k32.CloseHandle(handle)


def held_conversations():
    """目前被鎖住的對話 id（排除法才用；每個鎖檔各開關一次）。"""
    out = []
    for path in glob.glob(os.path.join(AGY_DIR, "presence", "*.lock")):
        cid = os.path.basename(path)[:-5]
        if lock_held(cid):
            out.append(cid)
    return out


def _db_uri(path):
    return "file:///" + urllib.parse.quote(path.replace("\\", "/").lstrip("/"), safe="/:") + "?mode=ro"


def conversations(ids):
    """對話摘要：{id: {欄位: 值}}。資料庫不在、打不開、被鎖、欄位改名時回傳 None（呼叫端整個略過 agy）。"""
    path = os.path.join(AGY_DIR, "conversation_summaries.db")
    if not os.path.isfile(path):
        return None
    ids = [i for i in ids if _ID_ONLY.match(i or "")]
    try:
        con = sqlite3.connect(_db_uri(path), uri=True, timeout=1.0)
        try:
            # 先確認欄位都在（沒有對話要查時也檢查，欄位改名就整個略過）
            con.execute(f"SELECT {', '.join(COLUMNS)} FROM conversation_summaries LIMIT 0").fetchall()
            rows = []
            if ids:
                marks = ",".join("?" * len(ids))
                rows = con.execute(f"SELECT {', '.join(COLUMNS)} FROM conversation_summaries WHERE conversation_id IN ({marks})",
                                   ids).fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return None
    return {r[0]: dict(zip(COLUMNS, r)) for r in rows}


def db_time(text):
    """資料庫的時間是「2026-12-11 23:42:33.8576628+00:00」（UTC，空白分隔）。"""
    if not isinstance(text, str):
        return None
    return common.iso_to_epoch(text.strip().replace(" ", "T", 1))


def workspace_path(uris):
    """workspace_uris（JSON 字串陣列，file:/// 開頭）的第一個 → 本機路徑；日誌沒有工作區時才用。"""
    try:
        items = json.loads(uris or "[]")
    except ValueError:
        return None
    for u in items if isinstance(items, list) else []:
        if isinstance(u, str) and u.startswith("file:///"):
            p = urllib.parse.unquote(u[len("file:///"):])
            return p.replace("/", "\\") if os.name == "nt" else "/" + p
    return None


def collect(procs, now_ts, stall_s, detail=False):
    """終端機裡每個 agy.exe 一列，欄位與 Codex 列相同。detail 不影響內容（資料庫一次查完，成本很低）。"""
    found = cli_processes(procs)
    if not found or not os.path.isdir(AGY_DIR):
        return []
    entries = []
    for pid, chain in found:
        created = procs.created_epoch(pid)
        log = log_for(pid, created) if created else None
        conv = log.get("conv") if log else None
        how = "log" if conv else None
        if conv and lock_held(conv) is False:
            conv, how = None, None  # 日誌記的對話已不是這個程序開著的
        entries.append({"pid": pid, "chain": chain, "created": created, "log": log, "conv": conv, "how": how})
    # 排除法：日誌對不到對話的程序（不含日誌在、但還沒開始對話的新 session）只剩一個，沒人認領的被鎖對話也只剩一個
    lost = [e for e in entries if not e["conv"] and not (e["log"] and e["log"].get("conv") is None)]
    if len(lost) == 1:
        claimed = {e["conv"] for e in entries if e["conv"]}
        free = [c for c in held_conversations() if c not in claimed]
        if len(free) == 1:
            lost[0]["conv"], lost[0]["how"] = free[0], "lock"
    convs = conversations([e["conv"] for e in entries if e["conv"]])
    if convs is None:
        return []
    rows = []
    for e in entries:
        pid, log = e["pid"], e["log"]
        row = {"tool": "agy", "pid": pid, "pids": e["chain"], "host": procs.host(e["chain"]), "startedAt": e["created"],
               "state": "unknown", "id": None, "cwd": None, "project": "", "title": "", "lastActivity": None,
               "pendingTools": [], "lastError": False, "transcript": None, "match": e["how"]}
        c = convs.get(e["conv"]) if e["conv"] else None
        cwd = (log or {}).get("cwd") or (workspace_path(c.get("workspace_uris")) if c else None)
        row["cwd"] = cwd
        row["project"] = common.project_name(cwd)
        row["id"] = e["conv"]  # 剛建立、資料庫還沒有摘要的對話：有 id、狀態未知
        if c:
            row["title"] = c.get("title") or ""
            last = db_time(c.get("last_modified_time"))
            start = db_time(c.get("last_user_input_time"))
            row["lastActivity"] = last
            status = c.get("status")
            if status == RUNNING:
                row["state"] = "stalled" if last and now_ts - last > stall_s else "running"
                if start:
                    row["turn"] = {"startedAt": start, "seconds": max(0.0, now_ts - start)}
                row["since"] = start or last
            elif status == IDLE:
                row["state"] = "idle"
                row["since"] = last
        elif log and log.get("conv") is None:
            # 日誌對到了，但還沒開始任何對話（剛開的 agy，等使用者輸入）
            row["state"] = "idle"
            row["lastActivity"] = e["created"]
            row["since"] = e["created"]
        rows.append(row)
    return rows
