# 路徑： collector\cockpit\usage.py
# 帳號用量：Claude 的 5 小時／7 天由各 session 的狀態列寫進共用快取，Codex 取最新一次 rollout 額度回報，agy 的額度由背景查詢（agy_usage.py）寫進 agy 欄位；另存歷史樣本給 mod 畫走勢。
import json
import math
import os
import re
import time

from . import common

USAGE_PATH = os.path.join(common.DATA_DIR, "usage.json")
HISTORY_PATH = os.path.join(common.DATA_DIR, "usage_history.jsonl")
BROKEN_PATH = os.path.join(common.DATA_DIR, "usage-broken.json")  # 內容壞掉的快取改名留在這裡
STORE_LOCK = os.path.join(common.DATA_DIR, "usage.lock")
LOCK_WAIT = 2.0             # 秒：等別的程序寫完用量快取，最多等這麼久
READ_TRIES = 6              # 讀檔失敗時連第一次共試幾次，每次隔 READ_GAP 秒
READ_GAP = 0.03
WRITE_TRIES = 100           # 取代檔案失敗（別人正開著讀）時共試幾次，每次隔 0.005 秒
REBUILT_NOTICE = 30 * 60    # 秒：快取壞掉重建後，提示顯示這麼久
CLAUDE_WINDOWS = ("five_hour", "seven_day")
SAMPLE_EVERY = 120          # 秒：歷史樣本最密兩分鐘一筆
HISTORY_KEEP = 8 * 86400    # 秒：保留 8 天（7 天視窗再多一天）
HISTORY_MAX_BYTES = 2 * 1024 * 1024
AGY_STALE = 30 * 60         # 秒：agy 額度最近一次成功查詢超過這麼久就不顯示（背景每 5 分鐘查一次，連續六次沒成功）


OFFICIAL = "official"        # 官方 /usage：伺服器當下的數字，一律視為新回應
SOURCE_RE = re.compile(r"(sl|mod):[0-9A-Za-z-]{8,64}")


class CacheUnreadable(Exception):
    """用量快取存在但讀不到；broken 為真代表讀得到檔案、內容卻壞掉。"""

    def __init__(self, broken):
        super().__init__("用量快取" + ("內容壞掉" if broken else "讀不到"))
        self.broken = broken


def _read_store():
    """讀用量快取。檔案真的不存在才回傳空的；讀檔失敗（例如別的程序正在取代它）或內容壞掉，短暫重試後丟出 CacheUnreadable，
    不能當成空的：拿空內容寫回去會清掉總量與所有來源記錄。"""
    broken = missing = False
    for i in range(READ_TRIES):
        if i:
            time.sleep(READ_GAP)
        try:
            with open(USAGE_PATH, encoding="utf-8") as f:
                store = json.load(f)
            if isinstance(store, dict):
                return store
            broken, missing = True, False
        except FileNotFoundError:
            if missing:  # 連續兩次都說沒有，才算真的不存在
                return {}
            missing = True
        except ValueError:
            broken, missing = True, False
        except OSError:
            broken, missing = False, False
    raise CacheUnreadable(broken)


def _update(change):
    """所有寫入用量快取的地方都走這裡：拿到鎖之後才讀、改、寫，多個程序同時更新也不會互相蓋掉。
    change(store) 直接改內容，回傳 False 代表沒有變更、不用寫。拿不到鎖或讀不到檔就放棄這次寫入，舊內容原樣留著。
    內容壞掉的檔案改名成 usage-broken.json 留著，從空的重建，並記下時間讓狀態列提示。"""
    with common.file_lock(STORE_LOCK, LOCK_WAIT) as got:
        if not got:
            return False
        rebuilt = False
        try:
            store = _read_store()
        except CacheUnreadable as e:
            if not e.broken:
                return False
            try:
                os.replace(USAGE_PATH, BROKEN_PATH)
            except OSError:
                return False
            store, rebuilt = {"rebuiltAt": common.now()}, True
        if change(store) is False and not rebuilt:
            return False
        return common.write_json_atomic(USAGE_PATH, store, tries=WRITE_TRIES)


def record_claude(rate_limits, source=None):
    """狀態列收到的 rate_limits 是「該 session 最近一次 API 回應」的值；閒置 session 的值會過時，但狀態列仍會一直重畫、一直回報。
    合併規則（2026-11-16 Haley 裁定 D1A）：
    - 重置時間較新代表已進入新視窗，直接取代。
    - 有來源（sl:<session>＝狀態列、mod:<session>＝mod 面板、official＝官方 /usage）時，每個來源記住自己上次回報的值；
      值有變代表該來源剛收到伺服器的新回應，同一視窗內直接採用，比紀錄低也照用。
      Claude 用清除券後用量會變低、重置時間不變，靠這條才降得下來。
      值沒變的是閒置 session 的重畫，不採用，避免把舊的高數字拉回去。
    - 來源第一次回報分不出是新回應還是閒置 session 的舊數字，所以只記下來，比紀錄高才採用（2026-12-28 #44）。
    - 沒有來源（舊呼叫方式）時維持原規則：同一視窗內只增不減，取較大者。"""
    if not isinstance(rate_limits, dict):
        return
    if source is not None and source != OFFICIAL and not SOURCE_RE.fullmatch(str(source)):
        source = None
    _update(lambda store: _merge_claude(store, rate_limits, source))


def _merge_claude(store, rate_limits, source):
    """record_claude 的合併規則；有變更才回傳 True。"""
    claude = store.get("claude") or {}
    sources = store.get("claudeSources") or {}
    now_ts = common.now()
    changed = False
    for kind in CLAUDE_WINDOWS:
        w = rate_limits.get(kind)
        if not isinstance(w, dict) or w.get("used_percentage") is None:
            continue
        try:
            new = {"used": float(w["used_percentage"]), "resetsAt": float(w.get("resets_at") or 0)}
        except (TypeError, ValueError):
            continue
        fresh = False  # 確定是剛收到的新回應
        first = not source  # 分不出新舊：沒有來源，或這個來源第一次回報
        if source == OFFICIAL:
            fresh = True
        elif source:
            last = (sources.get(source) or {}).get(kind)
            first = last is None
            fresh = not first and last != new
            if last != new:
                sources.setdefault(source, {})[kind] = new
                changed = True
        old = claude.get(kind)
        # 官方 /usage 的重置時間只精確到分鐘、狀態列給的是整點秒數，所以兩分鐘內都算同一個視窗
        newer_window = old is None or new["resetsAt"] > old.get("resetsAt", 0) + 120
        same_window = old is not None and abs(new["resetsAt"] - old.get("resetsAt", 0)) <= 120
        take = newer_window or (same_window and ((fresh and new["used"] != old.get("used"))
                                                 or (first and new["used"] > old.get("used", 0))))
        if take:
            claude[kind] = {**new, "seenAt": now_ts}
            changed = True
        elif source == OFFICIAL and same_window:
            # 數字沒變也是剛向伺服器確認過的，更新時間要跟著前進，讀取端才不會當成過期
            claude[kind] = {**old, "seenAt": now_ts}
            changed = True
    # 來源記錄裡的視窗都已過重置時間就刪掉：那個 session 之後再回報舊視窗，也會被「較舊視窗不採用」擋下
    for sid in list(sources):
        if all((v or {}).get("resetsAt", 0) < now_ts for v in sources[sid].values()):
            del sources[sid]
            changed = True
    if changed:
        store["claude"] = claude
        store["claudeSources"] = sources
    return changed


# ---- context 上限（Haley 2026-12-12 D3 A：比例以自動壓縮門檻為準，旁邊標上限） ----
# 狀態列輸入的 context_window.used_percentage 是「最後一次請求的輸入 token ÷ 自動壓縮門檻」（沒開自動壓縮時是模型上限），
# 但輸入裡只有模型上限 context_window_size，沒有門檻本身；所以由同一份輸入的 token 數 ÷ 比例反推。
# 比例是整數（四捨五入），一次只能算出一個區間；同一個 session 的多次回報取交集，區間夠窄才定出上限。
CTX_SLACK = 0.005       # 比例與 token 不一定出自同一刻：區間兩端各再放寬 0.5%
CTX_MAX_SPREAD = 0.1    # 區間寬度超過中點的 10%（比例約低於 10% 時）資訊不足，不定上限
_NICE_STEPS = (100000, 50000, 10000, 5000, 1000, 100)


def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def ctx_input_tokens(ctx):
    """狀態列輸入裡最後一次請求的輸入 token（含快取寫入與讀取）：優先用 current_usage 三項相加，沒有時用 total_input_tokens。"""
    cur = ctx.get("current_usage")
    if isinstance(cur, dict):
        vals = [_num(cur.get(k)) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")]
        total = sum(v for v in vals if v is not None)
        if total > 0:
            return total
    total = _num(ctx.get("total_input_tokens"))
    return total if total and total > 0 else None


def ctx_limit_range(tokens, pct):
    """一次回報能確定的上限區間 (下限, 上限)：比例是整數時代表真值落在 ±0.5 之內。算不出來回傳 None。"""
    pct = _num(pct)
    if not tokens or pct is None or pct <= 0:
        return None
    half = 0.5 if pct.is_integer() else 0.005
    if pct <= half:
        return None
    return (tokens / ((pct + half) / 100) * (1 - CTX_SLACK), tokens / ((pct - half) / 100) * (1 + CTX_SLACK))


def nice_limit(lo, hi, window=None):
    """區間內最「整」的數：模型上限在區間內就是它（沒開自動壓縮）；否則依 10 萬、5 萬、1 萬、5 千、1 千、100 的順序，
    取第一個在區間內有倍數的級距，挑最接近中點的那個。區間太寬（資訊不足）回傳 None。"""
    mid = (lo + hi) / 2
    if mid <= 0 or (hi - lo) / mid > CTX_MAX_SPREAD:
        return None
    if window and lo <= window <= hi:
        return int(window)
    for step in _NICE_STEPS:
        first = math.ceil(lo / step) * step
        if first <= hi:
            last = math.floor(hi / step) * step
            return int(min(range(int(first), int(last) + 1, step), key=lambda v: abs(v - mid)))
    return int(round(mid))


def _ctx_limit(ctx, old):
    """本次回報與舊快取合併出的 (上限, 區間)。模型上限換了（換模型）就不沿用舊區間；
    新區間和舊區間沒有交集（門檻中途改了）就以新的為準。"""
    window = _num(ctx.get("context_window_size"))
    rng = ctx_limit_range(ctx_input_tokens(ctx), ctx.get("used_percentage"))
    if rng and window and rng[0] > window:
        rng = None  # 門檻不會大於模型上限：token 數和比例對不上，這次不採用
    same = old.get("size") == ctx.get("context_window_size")
    prev = old.get("range") if same else None
    if rng and isinstance(prev, list) and len(prev) == 2:
        lo, hi = max(rng[0], prev[0]), min(rng[1], prev[1])
        rng = (lo, hi) if lo <= hi else rng
    elif not rng and isinstance(prev, list) and len(prev) == 2:
        rng = tuple(prev)
    if not rng:
        return (old.get("limit") if same else None), None
    limit = nice_limit(rng[0], rng[1], window)
    if limit is None and same:
        limit = old.get("limit")
    return limit, [math.floor(rng[0]), math.ceil(rng[1])]


def record_session_ctx(data):
    """狀態列收到的本 session context 比例、上限與花費，寫成 ctx\\<session_id>.json 給總覽與 VS Code 面板用；回傳寫入（或沿用）的內容。
    size 是模型上限，limit 是比例的分母（自動壓縮門檻，沒開時等於模型上限），range 是反推上限用的區間。
    這些數字只有 Claude Code 自己知道（依模型與設定而異），所以由各 session 的狀態列回報，不在收集端推算。"""
    sid = str(data.get("session_id") or "")
    ctx = data.get("context_window") or {}
    pct = ctx.get("used_percentage")
    if not re.fullmatch(r"[0-9A-Za-z-]{8,64}", sid) or pct is None:
        return None
    path = os.path.join(common.CTX_DIR, f"{sid}.json")
    old = common.read_json(path)
    old = old if isinstance(old, dict) else {}
    limit, rng = _ctx_limit(ctx, old)
    new = {"pct": float(pct), "size": ctx.get("context_window_size"), "limit": limit, "range": rng,
           "cost": (data.get("cost") or {}).get("total_cost_usd"), "model": (data.get("model") or {}).get("id")}
    if any(old.get(k) != v for k, v in new.items()):
        new["at"] = common.now()
        common.write_json_atomic(path, new)
        return new
    return {**new, "at": old.get("at")}


def _set_fields(key, fields):
    """更新快取裡某一段（claudeUsage 或 agy）的幾個欄位，其他欄位原樣留著。"""
    def change(store):
        store[key] = {**(store.get(key) or {}), **fields}
    _update(change)


def record_usage_text(parsed, now_ts):
    """官方 /usage 的解析結果（見 usage_fetch.py）：模型專屬額度寫進 claudeUsage；
    5 小時與 7 天是伺服器現在的數字，比各 session 最近一次回應時的值新，一併併入原本的合併規則。"""
    _set_fields("claudeUsage", {"seenAt": now_ts, "models": parsed.get("models") or {}})
    windows = {}
    for kind in CLAUDE_WINDOWS:
        w = parsed.get(kind)
        if w and w.get("resetsAt"):
            windows[kind] = {"used_percentage": w["used"], "resets_at": w["resetsAt"]}
    record_claude(windows, OFFICIAL)


def mark_usage_try(now_ts):
    """記下最近一次嘗試重抓的時間：抓失敗時也要等一個間隔才重試，不會每次狀態列更新都去敲一次。"""
    _set_fields("claudeUsage", {"tryAt": now_ts})


def mark_usage_unread(labels):
    """記下官方 /usage 這次有哪幾行讀不到（空清單＝全部讀得到），狀態列據此提示，不讓舊數字看起來像新的。"""
    _set_fields("claudeUsage", {"unread": list(labels)})


def record_agy(parsed, now_ts):
    """agy 額度的解析結果（見 agy_usage.py）寫進快取的 agy 欄位。只在查詢成功時呼叫；失敗時舊的內容原樣留著，不被覆寫。"""
    _set_fields("agy", {"seenAt": now_ts, "groups": parsed.get("groups") or []})


def mark_agy_try(now_ts):
    """記下最近一次嘗試查 agy 額度的時間：失敗時也要等一個間隔才重試；與 Claude 的 tryAt 各記各的。"""
    _set_fields("agy", {"tryAt": now_ts})


def record_codex(found):
    """found：(事件時間, rate_limits)；比快取裡的新才寫。"""
    if not found:
        return
    ts, rate = found

    def change(store):
        if not ts or ts <= ((store.get("codex") or {}).get("ts") or 0):
            return False
        store["codex"] = {"ts": ts, "rate": rate}
    _update(change)


def codex_scan_due(now_ts, every):
    """距離上次翻 rollout 超過 every 秒才回 True，並記下這次的時間（多個狀態列同時跑時，最多一個去翻）。"""
    def change(store):
        if now_ts - (store.get("codexScanAt") or 0) < every:
            return False
        store["codexScanAt"] = now_ts
    return _update(change)


def _codex_window(w, now_ts):
    if not isinstance(w, dict) or w.get("used_percent") is None:
        return None
    resets = w.get("resets_at")
    used = float(w["used_percent"])
    return {"used": None if resets and resets < now_ts else used, "resetsAt": resets,
            "windowMinutes": w.get("window_minutes")}


def agy_group_label(name):
    """群組名稱換成畫面上的標籤：去掉結尾的「 Models」「 models」（Gemini Models → Gemini、Claude and GPT models → Claude and GPT）；
    去完是空的、或本來就沒有名稱就照原樣。VS Code 擴充（lib.js）與 mod 面板（register.tsx）各有一份同樣的規則，改這裡要一起改。"""
    name = str(name or "").strip()
    for suffix in (" Models", " models"):
        if name.endswith(suffix) and name[:-len(suffix)].strip():
            return name[:-len(suffix)].strip()
    return name


def agy_groups(agy):
    """快照的 agy 欄位換成畫面要逐組顯示的清單 [(組名標籤, 視窗清單)]：依 groups 的順序，沒有視窗的群組略過。
    沒有 groups 的舊資料退回 windows，當作一組沒有名稱的群組（畫面與以前相同）。"""
    if not isinstance(agy, dict):
        return []
    groups = agy.get("groups")
    if not isinstance(groups, list) or not groups:
        groups = [{"name": "", "windows": agy.get("windows")}]
    out = []
    for g in groups:
        windows = g.get("windows") if isinstance(g, dict) else None
        if isinstance(windows, list) and windows:
            out.append((agy_group_label(g.get("name")), windows))
    return out


def agy_snapshot(cur, now_ts):
    """快取裡的 agy 額度換成給畫面用的樣子；沒有、或最近一次成功查詢已超過 AGY_STALE（之後一直查不到：沒登入、agy 不見了）就回傳 None，不顯示。
    groups 是全部群組（保持 agy 給的順序，每組的視窗依長短排好），畫面逐組顯示；
    windows 只為舊的讀取端保留（Gemini 那組：名稱含 gemini 的群組，沒有就取第一組），新的讀取端請讀 groups。
    重置時間已過的視窗用量未知（要等下一次查詢），used 回傳 None；沒有重置時間的視窗照常顯示用量。"""
    if not isinstance(cur, dict) or not cur.get("groups"):
        return None
    seen = cur.get("seenAt") or 0
    if now_ts - seen > AGY_STALE:
        return None
    groups = []
    for g in cur["groups"]:
        windows = []
        for w in g.get("windows") or []:
            reset = w.get("resetsAt")
            windows.append({**w, "used": None if reset and reset < now_ts else w.get("used")})
        if windows:
            groups.append({"name": g.get("name") or "", "windows": windows})
    if not groups:
        return None
    primary = next((g for g in groups if "gemini" in g["name"].lower()), groups[0])
    return {"seenAt": seen, "windows": primary["windows"], "groups": groups}


def snapshot(now_ts):
    """目前的帳號用量。重置時間已過的視窗用量未知（下一次 API 回應才知道），used 回傳 None。"""
    notice = None
    try:
        store = _read_store()
        if now_ts - (store.get("rebuiltAt") or 0) < REBUILT_NOTICE:
            notice = "用量紀錄曾損壞，已重建"
    except CacheUnreadable as e:
        store, notice = {}, str(e)
    out = {"claude": {}, "codex": None, "agy": agy_snapshot(store.get("agy"), now_ts)}
    out["claude"]["notice"] = notice
    for kind in CLAUDE_WINDOWS:
        w = (store.get("claude") or {}).get(kind)
        if w:
            reset = w.get("resetsAt") or 0
            out["claude"][kind] = {"used": None if reset and reset < now_ts else w.get("used"), "resetsAt": reset,
                                   "seenAt": w.get("seenAt")}
    # 模型專屬的每週額度（例如 Fable），來自官方 /usage 的背景查詢；還沒查過就是空清單
    cu = store.get("claudeUsage") or {}
    out["claude"]["models"] = []
    out["claude"]["unread"] = cu.get("unread") or []
    for label, w in (cu.get("models") or {}).items():
        reset = w.get("resetsAt") or 0
        out["claude"]["models"].append({"label": label, "used": None if reset and reset < now_ts else w.get("used"),
                                        "resetsAt": reset, "seenAt": cu.get("seenAt")})
    codex = store.get("codex")
    if codex and isinstance(codex.get("rate"), dict):
        rate = codex["rate"]
        out["codex"] = {"primary": _codex_window(rate.get("primary"), now_ts),
                        "secondary": _codex_window(rate.get("secondary"), now_ts),
                        "plan": rate.get("plan_type"), "ts": codex.get("ts")}
    return out


def _sample(snap):
    c = snap.get("claude") or {}
    x = snap.get("codex") or {}
    return {"c5": (c.get("five_hour") or {}).get("used"), "c7": (c.get("seven_day") or {}).get("used"),
            "x1": (x.get("primary") or {}).get("used"), "x2": (x.get("secondary") or {}).get("used")}


def append_history(snap, now_ts):
    sample = _sample(snap)
    if all(v is None for v in sample.values()):
        return
    _, lines = common.read_tail_lines(HISTORY_PATH, 4096)
    last = common.loads(lines[-1]) if lines else None
    if last:
        same = all(abs((last.get(k) or 0) - (v or 0)) < 0.5 for k, v in sample.items())
        if same and now_ts - (last.get("t") or 0) < SAMPLE_EVERY:
            return
    os.makedirs(common.DATA_DIR, exist_ok=True)
    try:
        with open(HISTORY_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": int(now_ts), **sample}) + "\n")
        if os.path.getsize(HISTORY_PATH) > HISTORY_MAX_BYTES:
            keep = read_history(now_ts - HISTORY_KEEP)
            tmp = HISTORY_PATH + f".{os.getpid()}.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.writelines(json.dumps(r) + "\n" for r in keep)
            os.replace(tmp, HISTORY_PATH)
    except OSError:
        pass


def sparks(now_ts, codex_minutes=None):
    """把歷史樣本切成固定格數、每格取最大值，給 mod 畫走勢；在這裡先切好，mod 每 5 秒拿到的只有幾十個數字。
    Claude 5 小時：20 格（每格 15 分）；Claude 7 天與 Codex：28 格（每格 6 小時，Codex 視窗不是 7 天時依視窗長度切）。"""
    plans = {"c5": (5 * 3600, 20), "c7": (7 * 86400, 28), "x1": ((codex_minutes or 10080) * 60, 28)}
    since = now_ts - max(span for span, _ in plans.values())
    rows = read_history(since)
    out = {}
    for key, (span, cells) in plans.items():
        step = span / cells
        buckets = [None] * cells
        for r in rows:
            v = r.get(key)
            age = now_ts - (r.get("t") or 0)
            if v is None or age < 0 or age >= span:
                continue
            i = cells - 1 - int(age // step)
            buckets[i] = v if buckets[i] is None else max(buckets[i], v)
        out[key] = buckets
    return out


def read_history(since_ts):
    out = []
    try:
        with open(HISTORY_PATH, encoding="utf-8") as f:
            for line in f:
                o = common.loads(line)
                if o and (o.get("t") or 0) >= since_ts:
                    out.append(o)
    except OSError:
        pass
    return out
