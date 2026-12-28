# 路徑： collector\tests\test_cockpit.py
# 收集程式核心計算的單元測試（標準函式庫 unittest，不需安裝套件）：context 比例、壓縮後歸零、非終端機 session 過濾、終端機名稱對應、用量合併、ISO 時間、
# 標題與編號、Fable 用量解析、狀態列排版、工作流程代理的狀態與增量解析、讀取紀錄。
# 用法：python -X utf8 -B -m unittest discover -s collector/tests -v（在 haley-cockpit 資料夾下執行）
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

# 在匯入收集程式之前，把它的資料資料夾導到暫存區，測試不碰真正的用量快取
_DATA = tempfile.mkdtemp(prefix="haley-cockpit-test-")
os.environ["HALEY_COCKPIT_DATA"] = _DATA
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from unittest import mock  # noqa: E402

import statusline  # noqa: E402
from cockpit import board, claude_sessions, codex_sessions, common, skills, updater, usage, usage_fetch, winproc, workflows  # noqa: E402


def tearDownModule():
    shutil.rmtree(_DATA, ignore_errors=True)


def assistant(rid, inp=0, cache_create=0, cache_read=0, out=0, ts="2026-10-17T00:00:00Z"):
    return {"type": "assistant", "timestamp": ts, "requestId": rid,
            "message": {"usage": {"input_tokens": inp, "cache_creation_input_tokens": cache_create,
                                  "cache_read_input_tokens": cache_read, "output_tokens": out}, "content": []}}


class ContextTokens(unittest.TestCase):
    def test_last_request_input_is_context(self):
        """最後一次請求的輸入加快取，就是當下 context 的大小。"""
        st = claude_sessions._new_state("x")
        claude_sessions._feed(st, assistant("r1", inp=2, cache_create=500, cache_read=340868, out=6))
        self.assertEqual(st["ctxTokens"], 341370)
        claude_sessions._feed(st, assistant("r2", inp=3, cache_read=400000))
        self.assertEqual(st["ctxTokens"], 400003)

    def test_split_request_rows_take_max(self):
        """同一個請求拆成多列時取最大值，不重複累加。"""
        st = claude_sessions._new_state("x")
        claude_sessions._feed(st, assistant("r1", inp=2, cache_read=1000))
        claude_sessions._feed(st, assistant("r1", inp=2, cache_read=1000, out=50))
        self.assertEqual(st["ctxTokens"], 1002)

    def test_error_row_does_not_overwrite(self):
        """API 錯誤訊息列的用量是 0，不能蓋掉上一次的數字。"""
        st = claude_sessions._new_state("x")
        claude_sessions._feed(st, assistant("r1", inp=10, cache_read=90))
        claude_sessions._feed(st, {**assistant("r2"), "isApiErrorMessage": True})
        self.assertEqual(st["ctxTokens"], 100)

    def test_compaction_resets_until_next_request(self):
        """壓縮之後、下一次請求之前不知道 context 多大：先歸零，不沿用壓縮前的數字。"""
        st = claude_sessions._new_state("x")
        claude_sessions._feed(st, assistant("r1", cache_read=500000))
        claude_sessions._feed(st, {"type": "system", "subtype": "compact_boundary", "timestamp": "2026-10-17T00:01:00Z"})
        self.assertIsNone(st["ctxTokens"])
        claude_sessions._feed(st, {"type": "user", "isCompactSummary": True, "timestamp": "2026-10-17T00:01:01Z",
                                   "message": {"content": "摘要"}})
        self.assertIsNone(st["ctxTokens"])
        claude_sessions._feed(st, assistant("r2", cache_read=30000))
        self.assertEqual(st["ctxTokens"], 30000)

    def test_subagent_requests_are_ignored(self):
        """子代理（sidechain）的請求不是主對話的 context。"""
        st = claude_sessions._new_state("x")
        claude_sessions._feed(st, assistant("r1", cache_read=1000))
        claude_sessions._feed(st, {**assistant("r2", cache_read=999999), "isSidechain": True})
        self.assertEqual(st["ctxTokens"], 1000)


def tool_call(tid, name, **args):
    return {"type": "assistant", "timestamp": "2026-10-17T00:00:00Z", "requestId": tid,
            "message": {"content": [{"type": "tool_use", "id": tid, "name": name, "input": args}]}}


def read_result(tid, start, num, total, ts="2026-10-17T00:00:01Z", error=False):
    return {"type": "user", "timestamp": ts, "toolUseResult": {"type": "text", "file": {
        "filePath": "x", "content": "機密內文", "startLine": start, "numLines": num, "totalLines": total}},
            "message": {"content": [{"type": "tool_result", "tool_use_id": tid, "is_error": error}]}}


class Reads(unittest.TestCase):
    def test_split_reads_merge_to_complete(self):
        """分兩段讀到檔尾算讀完；只讀一段算部分。"""
        st = claude_sessions._new_state("x")
        claude_sessions._feed(st, tool_call("t1", "Read", file_path="D:\\a.md"))
        claude_sessions._feed(st, read_result("t1", 1, 100, 250))
        row = claude_sessions.read_view(st, [])["files"][0]
        self.assertEqual((row["lines"], row["total"], row["complete"]), (100, 250, False))
        claude_sessions._feed(st, tool_call("t2", "Read", file_path="D:\\a.md", offset=101))
        claude_sessions._feed(st, read_result("t2", 101, 150, 250))
        row = claude_sessions.read_view(st, [])["files"][0]
        self.assertEqual((row["count"], row["lines"], row["complete"]), (2, 250, True))

    def test_failed_read_and_content_not_kept(self):
        """失敗的讀取不算；快取與輸出都不留檔案內文。"""
        st = claude_sessions._new_state("x")
        claude_sessions._feed(st, tool_call("t1", "Read", file_path="D:\\gone.md"))
        claude_sessions._feed(st, read_result("t1", 1, 0, 0, error=True))
        self.assertEqual(claude_sessions.read_view(st, [])["files"], [])
        claude_sessions._feed(st, tool_call("t2", "Read", file_path="D:\\b.md"))
        claude_sessions._feed(st, read_result("t2", 1, 5, 5))
        self.assertNotIn("機密內文", json.dumps(st, ensure_ascii=False))

    def test_image_has_no_lines(self):
        st = claude_sessions._new_state("x")
        claude_sessions._feed(st, tool_call("t1", "Read", file_path="D:\\a.png"))
        claude_sessions._feed(st, {"type": "user", "toolUseResult": {"type": "image"},
                                   "message": {"content": [{"type": "tool_result", "tool_use_id": "t1"}]}})
        self.assertTrue(claude_sessions.read_view(st, [])["files"][0]["complete"])

    def test_instructions_attachment_keeps_path_only(self):
        st = claude_sessions._new_state("x")
        claude_sessions._feed(st, {"type": "attachment", "timestamp": "2026-10-17T00:00:00Z", "attachment": {
            "type": "instructions", "files": [{"path": "D:\\CLAUDE.md", "type": "Project", "content": "規範內文"}]}})
        claude_sessions._feed(st, {"type": "attachment", "attachment": {"type": "file", "filename": "D:\\b.md", "content": {}}})
        self.assertEqual([(r["path"], r["type"]) for r in claude_sessions.read_view(st, [])["loaded"]],
                         [("D:\\CLAUDE.md", "Project"), ("D:\\b.md", "Mention")])
        self.assertNotIn("規範內文", json.dumps(st, ensure_ascii=False))

    def test_subagent_reads_are_merged(self):
        """子代理的紀錄檔每列都是 sidechain；以 sub 狀態解析才讀得到，與主對話合併時行數取聯集。"""
        main = claude_sessions._new_state("m")
        claude_sessions._feed(main, tool_call("t1", "Read", file_path="D:/a.md"))
        claude_sessions._feed(main, read_result("t1", 1, 50, 100))
        sub = claude_sessions._new_state("s", sub=True)
        claude_sessions._feed(sub, {**tool_call("t2", "Read", file_path="D:\\a.md"), "isSidechain": True})
        claude_sessions._feed(sub, {**read_result("t2", 51, 50, 100), "isSidechain": True})
        claude_sessions._feed(sub, {**tool_call("t3", "Read", file_path="D:\\c.md"), "isSidechain": True})
        claude_sessions._feed(sub, {**read_result("t3", 1, 1, 1), "isSidechain": True})
        view = claude_sessions.read_view(main, [sub])
        rows = {r["path"]: r for r in view["files"]}
        self.assertTrue(rows["D:/a.md"]["complete"])
        self.assertTrue(rows["D:/a.md"]["main"])
        self.assertFalse(rows["D:\\c.md"]["main"])
        self.assertEqual(view["agents"], 1)

    def test_shell_paths_are_guessed_from_command(self):
        f = claude_sessions.shell_read_paths
        self.assertEqual(f("cat README.md | head -5"), ["README.md"])
        self.assertEqual(f("sed -n '1,30p' src/a.py > out.txt"), ["src/a.py"])
        self.assertEqual(f("Get-Content -LiteralPath 'D:\\a b\\c.md' -Encoding utf8; ls"), ["D:\\a b\\c.md"])
        self.assertEqual(f("python x.py --cat a.md"), [])
        self.assertEqual(f("git log -5"), [])

    def test_searches_only_counted(self):
        st = claude_sessions._new_state("x")
        claude_sessions._feed(st, tool_call("t1", "Grep", pattern="秘密字串"))
        claude_sessions._feed(st, tool_call("t2", "Glob", pattern="*.md"))
        self.assertEqual(claude_sessions.read_view(st, [])["searches"], {"Grep": 1, "Glob": 1})
        self.assertNotIn("秘密字串", json.dumps(st, ensure_ascii=False))


class ContextPercent(unittest.TestCase):
    def setUp(self):
        os.makedirs(common.CTX_DIR, exist_ok=True)

    def _ctx_file(self, sid, **doc):
        common.write_json_atomic(os.path.join(common.CTX_DIR, f"{sid}.json"), doc)

    def test_tokens_over_reported_window(self):
        """舊快取（沒有 limit 欄位）：照舊以紀錄檔的 token 數除以狀態列回報的視窗大小，不報錯。"""
        self._ctx_file("aaaaaaaa-1", pct=0.0, size=1000000)
        rows = [{"tool": "claude", "id": "aaaaaaaa-1", "state": "idle", "ctxTokens": 250000, "lastActivity": 1.0}]
        board.attach_claude_ctx(rows)
        self.assertEqual(rows[0]["ctx"]["pct"], 25.0)
        self.assertEqual(rows[0]["ctx"]["size"], 1000000)
        self.assertNotIn("ctxTokens", rows[0])

    @staticmethod
    def _sl(sid, pct, tokens=None, size=1000000, total=None):
        """狀態列輸入的 context_window（虛構 session）：current_usage 拆成三項，或只有 total_input_tokens。"""
        cw = {"used_percentage": pct, "context_window_size": size}
        if tokens is not None:
            cw["current_usage"] = {"input_tokens": 3, "cache_creation_input_tokens": 1000, "cache_read_input_tokens": tokens - 1003,
                                   "output_tokens": 50}
        if total is not None:
            cw["total_input_tokens"] = total
        return {"session_id": sid, "context_window": cw}

    def test_threshold_limit_matches_statusline(self):
        """有自動壓縮門檻：狀態列 84%＝333,886 ÷ 門檻，反推出 400k 寫進快取；總覽用同一個上限，比例與狀態列一致（D3 A）。"""
        doc = usage.record_session_ctx(self._sl("bbbbbbbb-1", 84, tokens=333886))
        self.assertEqual((doc["limit"], doc["size"]), (400000, 1000000))
        saved = common.read_json(os.path.join(common.CTX_DIR, "bbbbbbbb-1.json"))
        self.assertEqual(saved["limit"], 400000)
        rows = [{"tool": "claude", "id": "bbbbbbbb-1", "state": "idle", "ctxTokens": 333886, "lastActivity": 1.0}]
        board.attach_claude_ctx(rows)
        self.assertEqual(rows[0]["ctx"]["pct"], 83.5)
        self.assertEqual(round(rows[0]["ctx"]["pct"]), 84)
        self.assertEqual((rows[0]["ctx"]["size"], rows[0]["ctx"]["window"]), (400000, 1000000))

    def test_other_threshold_from_total_input_tokens(self):
        """門檻不是寫死的：200k 的 session 也反推得出來；沒有 current_usage 時改用 total_input_tokens。"""
        doc = usage.record_session_ctx(self._sl("bbbbbbbb-2", 83, total=166555))
        self.assertEqual(doc["limit"], 200000)

    def test_no_threshold_uses_model_window(self):
        """沒開自動壓縮：比例的分母就是模型上限，上限標 1M。"""
        doc = usage.record_session_ctx(self._sl("bbbbbbbb-3", 25, tokens=250000))
        self.assertEqual(doc["limit"], 1000000)
        rows = [{"tool": "claude", "id": "bbbbbbbb-3", "state": "idle", "ctxTokens": 250000, "lastActivity": 1.0}]
        board.attach_claude_ctx(rows)
        self.assertEqual((rows[0]["ctx"]["pct"], rows[0]["ctx"]["size"]), (25.0, 1000000))

    def test_low_percent_waits_then_keeps_limit(self):
        """比例太低（區間太寬）先不定上限；之後比例夠高定出 400k；再回到低比例（例如剛壓縮完）沿用，不被拉走。"""
        self.assertIsNone(usage.record_session_ctx(self._sl("bbbbbbbb-4", 3, tokens=12000))["limit"])
        self.assertEqual(usage.record_session_ctx(self._sl("bbbbbbbb-4", 50, tokens=200000))["limit"], 400000)
        self.assertEqual(usage.record_session_ctx(self._sl("bbbbbbbb-4", 2, tokens=7000))["limit"], 400000)

    def test_model_change_and_bad_sample(self):
        """換模型（模型上限變了）不沿用舊上限；token 和比例對不上（算出來比模型上限還大）的那次不採用。"""
        self.assertEqual(usage.record_session_ctx(self._sl("bbbbbbbb-5", 80, tokens=160000, size=1000000))["limit"], 200000)
        self.assertIsNone(usage.record_session_ctx(self._sl("bbbbbbbb-5", 4, tokens=8000, size=200000))["limit"])
        self.assertIsNone(usage.record_session_ctx(self._sl("bbbbbbbb-6", 10, tokens=150000, size=1000000))["limit"])

    def test_nice_limit_and_short_text(self):
        """區間內取最整的數；區間太寬不猜；k／M 簡寫。"""
        self.assertEqual(usage.nice_limit(396488, 404040), 400000)
        self.assertEqual(usage.nice_limit(990000, 1010000, 1000000), 1000000)
        self.assertEqual(usage.nice_limit(161000, 163000), 162000)
        self.assertIsNone(usage.nice_limit(300000, 500000))
        self.assertEqual([statusline.short_tokens(n) for n in (400000, 1000000, 1500000, 166000, 999600, 512)],
                         ["400k", "1M", "1.5M", "166k", "1M", "512"])

    def test_statusline_shows_limit(self):
        """狀態列第 2 行：ctx <進度條> 84% /400k；還推不出上限時不標。"""
        data = {"context_window": {"used_percentage": 84}}
        plain = statusline._ANSI.sub("", statusline.line_session(data, {"running": 1}, 120, 400000))
        self.assertRegex(plain, r"^ctx \S+ 84% /400k")
        self.assertNotIn("/", statusline._ANSI.sub("", statusline.line_session(data, {"running": 1}, 120)).split("│")[0])

    def test_idle_without_tokens_hides_statusline_zero(self):
        """閒置、紀錄檔又沒有數字（剛壓縮完）時，不顯示狀態列回報的 0%。"""
        self._ctx_file("aaaaaaaa-2", pct=0.0, size=1000000)
        rows = [{"tool": "claude", "id": "aaaaaaaa-2", "state": "idle", "ctxTokens": None}]
        board.attach_claude_ctx(rows)
        self.assertNotIn("ctx", rows[0])

    def test_running_without_tokens_uses_live_value(self):
        """執行中又沒有紀錄數字時，採用狀態列的即時值。"""
        self._ctx_file("aaaaaaaa-3", pct=40.0, size=1000000)
        rows = [{"tool": "claude", "id": "aaaaaaaa-3", "state": "running", "ctxTokens": None}]
        board.attach_claude_ctx(rows)
        self.assertEqual(rows[0]["ctx"]["pct"], 40.0)
        self.assertNotIn("size", rows[0]["ctx"])
        # 快取有上限時一併帶上，比例本來就是狀態列以門檻算的
        self._ctx_file("aaaaaaaa-3", pct=40.0, size=1000000, limit=400000)
        rows = [{"tool": "claude", "id": "aaaaaaaa-3", "state": "running", "ctxTokens": None}]
        board.attach_claude_ctx(rows)
        self.assertEqual((rows[0]["ctx"]["pct"], rows[0]["ctx"]["size"]), (40.0, 400000))

    def test_unknown_window_is_not_guessed(self):
        """沒有視窗大小就不猜（猜錯會差 5 倍）。"""
        rows = [{"tool": "claude", "id": "aaaaaaaa-4", "state": "idle", "ctxTokens": 250000}]
        board.attach_claude_ctx(rows)
        self.assertNotIn("ctx", rows[0])

    def test_codex_percent_from_token_event(self):
        """Codex 的比例由 token 事件的最近一次請求與視窗大小算出。"""
        info = {"last_token_usage": {"total_tokens": 218444}, "model_context_window": 258400}
        self.assertEqual(codex_sessions._ctx_pct(info), 84.5)
        self.assertIsNone(codex_sessions._ctx_pct({}))


class Sessions(unittest.TestCase):
    def test_non_terminal_sessions_are_split_out(self):
        """登記檔 entrypoint 不是 cli 的 session（例如 VS Code 的 Claude 面板）不列入總覽。"""
        rows = [{"pid": 1, "entrypoint": "cli"}, {"pid": 2, "entrypoint": None}, {"pid": 3, "entrypoint": "claude-vscode"},
                {"pid": 4, "entrypoint": "sdk-ts"}]
        keep, others = board.split_non_terminal(rows)
        self.assertEqual([r["pid"] for r in keep], [1, 2])
        self.assertEqual([r["pid"] for r in others], [3, 4])

    def test_terminal_name_by_process_chain(self):
        """程序鏈上有某個終端機的 shell，就用那個終端機的名稱。"""
        rows = [{"pids": [11, 100, 9]}, {"pids": [22, 23, 200]}, {"pids": [33, 34]}]
        board.attach_terminals(rows, {100: ("甲", 0, "視窗"), 200: ("乙", 1, "視窗")})
        self.assertEqual([r.get("terminal") for r in rows], ["甲", "乙", None])
        self.assertEqual(rows[1]["terminalIndex"], 1)

    def test_stale_terminal_file_means_window_closed(self):
        """名稱檔超過 120 秒沒更新，視為那個視窗已關閉。"""
        os.makedirs(common.TERMINALS_DIR, exist_ok=True)
        now = time.time()
        common.write_json_atomic(os.path.join(common.TERMINALS_DIR, "terminals-1.json"),
                                 {"at": now - 10, "window": "w", "terminals": [{"pid": 5, "name": "新", "index": 0}]})
        common.write_json_atomic(os.path.join(common.TERMINALS_DIR, "terminals-2.json"),
                                 {"at": now - 500, "window": "w", "terminals": [{"pid": 6, "name": "舊", "index": 0}]})
        names = board.terminal_names(now)
        self.assertIn(5, names)
        self.assertNotIn(6, names)


class UsageMerge(unittest.TestCase):
    def setUp(self):
        if os.path.exists(usage.USAGE_PATH):
            os.remove(usage.USAGE_PATH)

    def _used(self):
        return usage.snapshot(time.time())["claude"]["five_hour"]["used"]

    def test_same_window_monotonic_new_window_replaces(self):
        """同一個計量視窗內只增不減；進入新視窗就取代。"""
        reset = time.time() + 3600
        usage.record_claude({"five_hour": {"used_percentage": 10, "resets_at": reset}})
        usage.record_claude({"five_hour": {"used_percentage": 5, "resets_at": reset}})
        self.assertEqual(self._used(), 10)
        usage.record_claude({"five_hour": {"used_percentage": 12, "resets_at": reset}})
        self.assertEqual(self._used(), 12)
        usage.record_claude({"five_hour": {"used_percentage": 1, "resets_at": reset + 18000}})
        self.assertEqual(self._used(), 1)

    def test_fresh_lower_reading_after_reset_coupon(self):
        """CL 用清除券：用量變低、重置時間不變。來源剛收到新回應（值有變）就採用，閒置 session 重畫的舊值不拉回去（D1A）。"""
        reset = time.time() + 86400
        a, b = "sl:aaaaaaaa-1111", "sl:bbbbbbbb-2222"
        usage.record_claude({"five_hour": {"used_percentage": 99, "resets_at": reset}}, a)
        usage.record_claude({"five_hour": {"used_percentage": 99, "resets_at": reset}}, b)
        self.assertEqual(self._used(), 99)
        usage.record_claude({"five_hour": {"used_percentage": 84, "resets_at": reset}}, a)
        self.assertEqual(self._used(), 84)
        usage.record_claude({"five_hour": {"used_percentage": 99, "resets_at": reset}}, b)  # 閒置的 b 重畫
        self.assertEqual(self._used(), 84)
        usage.record_claude({"five_hour": {"used_percentage": 85, "resets_at": reset}}, b)  # b 收到新回應
        self.assertEqual(self._used(), 85)

    def test_official_usage_always_fresh(self):
        """官方 /usage 是伺服器當下的數字：比紀錄低也採用，連續兩次相同也不擋。"""
        reset = time.time() + 86400
        usage.record_claude({"five_hour": {"used_percentage": 99, "resets_at": reset}}, "sl:aaaaaaaa-1111")
        usage.record_claude({"five_hour": {"used_percentage": 84, "resets_at": reset}}, usage.OFFICIAL)
        self.assertEqual(self._used(), 84)

    def test_bad_source_falls_back_to_monotonic(self):
        """來源格式不對（例如沒有 session_id）就當成沒有來源，維持只增不減。"""
        reset = time.time() + 86400
        usage.record_claude({"five_hour": {"used_percentage": 50, "resets_at": reset}}, "sl:")
        usage.record_claude({"five_hour": {"used_percentage": 40, "resets_at": reset}}, "sl:")
        self.assertEqual(self._used(), 50)

    def test_older_window_never_taken(self):
        """有來源也一樣：重置時間較舊的視窗（重置前的舊回應）不採用。"""
        reset = time.time() + 86400
        usage.record_claude({"five_hour": {"used_percentage": 5, "resets_at": reset}}, "sl:aaaaaaaa-1111")
        usage.record_claude({"five_hour": {"used_percentage": 90, "resets_at": reset - 18000}}, "sl:bbbbbbbb-2222")
        self.assertEqual(self._used(), 5)

    def test_codex_scan_throttled(self):
        """翻 rollout 找 Codex 額度最多每 60 秒一次。"""
        now = time.time()
        self.assertTrue(usage.codex_scan_due(now, 60))
        self.assertFalse(usage.codex_scan_due(now + 30, 60))
        self.assertTrue(usage.codex_scan_due(now + 61, 60))

    def test_codex_newest_rate_by_mtime(self):
        """檔名較舊、但剛寫入的 rollout（跑很久的 VS Code session）也要讀到；以事件時間較新的為準。"""
        old_dir = codex_sessions.SESSIONS_DIR
        root = tempfile.mkdtemp(dir=_DATA)
        day = os.path.join(root, "2026", "11", "16")
        os.makedirs(day)
        try:
            codex_sessions.SESSIONS_DIR = root
            now = time.time()
            for i in range(7):  # 7 個檔名較新但較舊寫入的檔，擠掉原本依檔名取前 6 個的範圍
                p = os.path.join(day, f"rollout-2026-11-16T05-0{i}-00-{i:08d}-0000-0000-0000-000000000000.jsonl")
                _jl(p, [{"type": "event_msg", "timestamp": _iso(now - 3600), "payload": {
                    "type": "token_count", "rate_limits": {"primary": {"used_percent": 51.0}}}}], "w")
                os.utime(p, (now - 3600, now - 3600))
            p = os.path.join(day, "rollout-2026-11-14T21-56-14-99999999-0000-0000-0000-000000000000.jsonl")
            _jl(p, [{"type": "event_msg", "timestamp": _iso(now - 60), "payload": {
                "type": "token_count", "rate_limits": {"primary": {"used_percent": 85.0}}}}], "w")
            ts, rate = codex_sessions.newest_rate()
            self.assertEqual(rate["primary"]["used_percent"], 85.0)
        finally:
            codex_sessions.SESSIONS_DIR = old_dir

    def test_expired_window_is_unknown(self):
        """重置時間已過的視窗，用量未知（要等下一次 API 回應）。"""
        usage.record_claude({"five_hour": {"used_percentage": 50, "resets_at": time.time() - 10}})
        self.assertIsNone(self._used())


class Titles(unittest.TestCase):
    def test_derived_name_is_not_a_title(self):
        """登記檔的 name 若是自動代號（derived），標題用 Claude 產生的 ai-title。"""
        s = {"name": "myproject-8e", "nameSource": "derived"}
        self.assertEqual(claude_sessions.display_title(s, "整理文件"), "整理文件")

    def test_derived_name_is_the_last_resort(self):
        """還沒有 ai-title（剛開、沒有對話）時，退回登記檔的名稱。"""
        s = {"name": "myproject-8e", "nameSource": "derived"}
        self.assertEqual(claude_sessions.display_title(s, None), "myproject-8e")

    def test_custom_name_wins(self):
        """使用者用 /rename 取的名字（nameSource 不是 derived）優先於 ai-title。"""
        s = {"name": "我的專案", "nameSource": "user"}
        self.assertEqual(claude_sessions.display_title(s, "整理文件"), "我的專案")

    def test_tail_takes_last_ai_title(self):
        """檔尾有好幾個 ai-title 時取最後一個（標題會隨對話更新）。"""
        path = os.path.join(_DATA, "t.jsonl")
        rows = [{"type": "ai-title", "aiTitle": "舊標題"},
                {"type": "assistant", "timestamp": "2026-10-17T00:00:00Z", "message": {"content": []}},
                {"type": "ai-title", "aiTitle": "新標題"}]
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n")
        self.assertEqual(claude_sessions.tail_state(path)["aiTitle"], "新標題")

    def test_incremental_state_keeps_ai_title(self):
        """增量解析也記住最新的 ai-title，檔尾剛好沒有標題列時有備用。"""
        st = claude_sessions._new_state("x")
        claude_sessions._feed(st, {"type": "ai-title", "aiTitle": "A"})
        claude_sessions._feed(st, {"type": "ai-title", "aiTitle": "B"})
        self.assertEqual(st["aiTitle"], "B")


class Host(unittest.TestCase):
    def _procs(self, table):
        p = winproc.Processes.__new__(winproc.Processes)
        p.table = table
        p._created = {}
        return p

    def test_host_kinds(self):
        """依程序鏈判斷 session 在哪種終端機裡。"""
        procs = self._procs({1: (2, "claude.exe"), 2: (3, "powershell.exe"), 3: (4, "Code.exe"),
                             11: (12, "claude.exe"), 12: (13, "OpenConsole.exe"), 13: (0, "WindowsTerminal.exe"),
                             21: (22, "claude.exe"), 22: (23, "cmd.exe"), 23: (0, "explorer.exe")})
        self.assertEqual(procs.host([1, 2, 3]), "vscode")
        self.assertEqual(procs.host([11, 12, 13]), "wt")
        self.assertEqual(procs.host([21, 22, 23]), "console")


USAGE_SAMPLE = """You are currently using your subscription to power your Claude Code usage

Current session: 11% used · resets Oct 17, 10:59am (Asia/Taipei)
Current week (all models): 45% used · resets Oct 22, 5:59am (Asia/Taipei)
Current week (Fable): 36% used · resets Oct 22, 6am (Asia/Taipei)

What's contributing to your limits usage?
"""


class ModelUsage(unittest.TestCase):
    def setUp(self):
        for p in (usage.USAGE_PATH, usage_fetch.LOCK_PATH):
            if os.path.exists(p):
                os.remove(p)

    def test_parse_official_usage_text(self):
        """session＝5 小時、week (all models)＝7 天、week (某模型)＝該模型自己的每週額度。"""
        now = time.mktime((2026, 10, 17, 9, 0, 0, 0, 0, -1))
        p = usage_fetch.parse_usage_text(USAGE_SAMPLE, now)
        self.assertEqual(p["five_hour"]["used"], 11.0)
        self.assertEqual(p["seven_day"]["used"], 45.0)
        self.assertEqual(p["models"]["Fable"]["used"], 36.0)
        self.assertEqual(time.strftime("%m-%d %H:%M", time.localtime(p["five_hour"]["resetsAt"])), "10-17 10:59")
        self.assertEqual(time.strftime("%m-%d %H:%M", time.localtime(p["models"]["Fable"]["resetsAt"])), "10-22 06:00")

    def test_other_models_and_missing_reset(self):
        """之後出現別的模型專屬額度、或沒有重置時間時，照樣解析。"""
        p = usage_fetch.parse_usage_text("Current week (Opus): 12.5% used\nCurrent week (Fable): 3% used", time.time())
        self.assertEqual(p["models"]["Opus"]["used"], 12.5)
        self.assertIsNone(p["models"]["Opus"]["resetsAt"])
        self.assertEqual(p["models"]["Fable"]["used"], 3.0)
        self.assertEqual(usage_fetch.parse_usage_text("沒有可解析的內容", time.time()), {"five_hour": None, "seven_day": None, "models": {}})

    def _reset_text(self, item):
        return time.strftime("%m-%d %H:%M", time.localtime(item["resetsAt"]))

    def test_day_of_week_format(self):
        """官方在 used 和 resets 之間多寫「day 4 of 7」：7 天、5 小時、單一模型三種行都讀得到比例與重置時間。"""
        now = time.mktime((2026, 12, 28, 7, 0, 0, 0, 0, -1))
        text = ("Current session: 11% used · resets Dec 28, 10:59am (Asia/Taipei)\n"
                "Current week (all models): 93% used · day 4 of 7 · resets Dec 31, 6am (Asia/Taipei)\n"
                "Current week (Fable): 91% used · resets Dec 31, 6am (Asia/Taipei)\n")
        for sample in (text, text.replace("\n", "\r\n")):
            p = usage_fetch.parse_usage_text(sample, now)
            self.assertEqual((p["five_hour"]["used"], self._reset_text(p["five_hour"])), (11.0, "12-28 10:59"))
            self.assertEqual((p["seven_day"]["used"], self._reset_text(p["seven_day"])), (93.0, "12-31 06:00"))
            self.assertEqual((p["models"]["Fable"]["used"], self._reset_text(p["models"]["Fable"])), (91.0, "12-31 06:00"))
            self.assertEqual(usage_fetch.unread_labels(sample, now), [])

    def test_any_note_between_used_and_resets(self):
        """used 和 resets 之間之後再多出別的說明，也讀得到。"""
        now = time.mktime((2026, 12, 28, 7, 0, 0, 0, 0, -1))
        for note in ("", " · day 4 of 7", " (high) · day 4 of 7 · on pace", " - 5% over plan", ", 12% left"):
            line = f"Current week (all models): 93% used{note} · resets Dec 31, 6am (Asia/Taipei)"
            p = usage_fetch.parse_usage_text(line, now)
            self.assertEqual((p["seven_day"]["used"], self._reset_text(p["seven_day"])), (93.0, "12-31 06:00"), line)

    def test_unread_labels(self):
        """是用量卻讀不到數字或重置時間的行要列出來；讀得到的、和用量無關的行不列。"""
        now = time.mktime((2026, 12, 28, 7, 0, 0, 0, 0, -1))
        self.assertEqual(usage_fetch.unread_labels(USAGE_SAMPLE, now), [])
        self.assertEqual(usage_fetch.unread_labels("Current plan: Max\n沒有用量", now), [])
        self.assertEqual(usage_fetch.unread_labels("Current session: 0% used", now), [])
        for line in ("Current week (all models): 7% left · resets Dec 31, 6am", "Current week (all models): 93% used",
                     "Current week (all models): 93% used · resets in 3 days", "Current week (all models) - 93%"):
            self.assertEqual(len(usage_fetch.unread_labels(line, now)), 1, line)
        self.assertEqual(usage_fetch.unread_labels("Current session: 11% used\nCurrent week (all models): 7% left", now),
                         ["session", "week (all models)"])

    def test_broken_line_does_not_eat_next_line(self):
        """某一行寫到一半（冒號、used 或 resets 之後就斷掉）時只有那一行讀不到，不能把下一行的內容當成自己的。"""
        now = time.mktime((2026, 12, 28, 7, 0, 0, 0, 0, -1))
        fable = "Current week (Fable): 91% used · resets Dec 31, 6am (Asia/Taipei)"
        for head in ("Current week (all models): 93% used · day 4 of 7 · resets", "Current week (all models): 93% used · resets ",
                     "Current week (all models): 93% used", "Current week (all models): 93%", "Current week (all models):", "Current week"):
            for sep in ("\n", "\r\n", "\n\n"):
                text = head + sep + fable
                p = usage_fetch.parse_usage_text(text, now)
                self.assertEqual((p["models"]["Fable"]["used"], self._reset_text(p["models"]["Fable"])), (91.0, "12-31 06:00"), text)
                self.assertIsNone((p["seven_day"] or {}).get("resetsAt"), text)
                self.assertEqual(len(usage_fetch.unread_labels(text, now)), 1, text)

    def test_broken_line_keeps_last_good_total(self):
        """7 天那一行缺重置時間：提示一行讀不到，總量與更新時間保留上次的，下一行的模型額度照常更新。"""
        now = time.mktime((2026, 12, 28, 7, 0, 0, 0, 0, -1))
        fable = "Current week (Fable): 91% used · resets Dec 31, 6am (Asia/Taipei)\n"
        with mock.patch.object(common, "now", return_value=now):
            self._fetch("Current week (all models): 94% used · day 4 of 7 · resets Dec 31, 6am (Asia/Taipei)\n" + fable, now)
        with mock.patch.object(common, "now", return_value=now + 600):
            self._fetch("Current week (all models): 93% used · day 4 of 7 · resets\n" + fable, now + 600)
        snap = usage.snapshot(now + 600)["claude"]
        self.assertEqual((snap["seven_day"]["used"], snap["seven_day"]["seenAt"]), (94.0, now))
        self.assertEqual([(m["label"], m["used"], m["seenAt"]) for m in snap["models"]], [("Fable", 91.0, now + 600)])
        self.assertEqual(snap["unread"], ["week (all models)"])

    def _fetch(self, text, now):
        done = mock.Mock(stdout=text.encode("utf-8"))
        with mock.patch.object(usage_fetch.shutil, "which", return_value="claude"), \
                mock.patch.object(usage_fetch.subprocess, "run", return_value=done):
            return usage_fetch.fetch(now)

    def test_same_number_still_refreshes_time(self):
        """官方回報的數字和快取相同時，更新時間也要變成這一次；閒置 session 重畫同一個數字則不變。"""
        reset = common.now() + 3 * 86400
        with mock.patch.object(common, "now", return_value=reset - 200000):
            usage.record_claude({"seven_day": {"used_percentage": 93, "resets_at": reset}}, "sl:aaaaaaaa-1111")
        later = reset - 190000
        with mock.patch.object(common, "now", return_value=later):
            usage.record_claude({"seven_day": {"used_percentage": 93, "resets_at": reset}}, "sl:aaaaaaaa-1111")
            self.assertEqual(usage.snapshot(later)["claude"]["seven_day"]["seenAt"], reset - 200000)
            usage.record_claude({"seven_day": {"used_percentage": 93, "resets_at": reset}}, usage.OFFICIAL)
        got = usage.snapshot(later)["claude"]["seven_day"]
        self.assertEqual((got["used"], got["seenAt"]), (93.0, later))

    def test_unread_line_is_shown_and_cleared(self):
        """有一行讀不到：舊數字留著，但狀態列要有提示；下次讀得到提示就消失。整份都讀不到也要提示，模型額度的更新時間不前進。"""
        now = time.mktime((2026, 12, 28, 7, 0, 0, 0, 0, -1))
        week = "Current week (all models): 93% used · day 4 of 7 · resets Dec 31, 6am (Asia/Taipei)\n"
        fable = "Current week (Fable): 91% used · resets Dec 31, 6am (Asia/Taipei)\n"

        def line():
            return statusline._ANSI.sub("", statusline.line_usage(usage.snapshot(now), now, 200))
        self._fetch(week + fable, now)
        self.assertNotIn("讀不到", line())
        self._fetch(week.replace("93% used", "6% left") + fable, now + 1)
        self.assertIn("93%", line())
        self.assertIn("/usage 有 1 行讀不到", line())
        self.assertIsNone(self._fetch("Current week (all models): 6% left\nCurrent week (Fable): 9% left\n", now + 2))
        self.assertIn("/usage 有 2 行讀不到", line())
        self.assertEqual(common.read_json(usage.USAGE_PATH)["claudeUsage"]["seenAt"], now + 1)
        self._fetch(week + fable, now + 3)
        self.assertNotIn("讀不到", line())

    def test_reset_rolls_into_next_year(self):
        """年底查到明年一月的重置時間，要算成明年。"""
        now = time.mktime((2026, 12, 30, 9, 0, 0, 0, 0, -1))
        epoch = usage_fetch.parse_reset("Jan 3, 6am", now)
        self.assertEqual(time.strftime("%Y-%m-%d %H:%M", time.localtime(epoch)), "2027-01-03 06:00")

    def test_refresh_interval_and_failed_try(self):
        """快取新就不重抓；超過 5 分鐘才重抓；嘗試失敗（只有 tryAt）也要等一個間隔。"""
        now = 1_000_000.0
        self.assertTrue(usage_fetch.due(now))
        common.write_json_atomic(usage.USAGE_PATH, {"claudeUsage": {"seenAt": now - 60}})
        self.assertFalse(usage_fetch.due(now))
        common.write_json_atomic(usage.USAGE_PATH, {"claudeUsage": {"seenAt": now - 900, "tryAt": now - 100}})
        self.assertFalse(usage_fetch.due(now))
        common.write_json_atomic(usage.USAGE_PATH, {"claudeUsage": {"seenAt": now - 900, "tryAt": now - 400}})
        self.assertTrue(usage_fetch.due(now))

    def test_spawn_only_when_due_and_not_locked(self):
        """到期才在背景啟動；鎖檔還新（另一個程序正在抓）就不再啟動。"""
        now = common.now()
        with mock.patch.object(usage_fetch.subprocess, "Popen") as popen:
            common.write_json_atomic(usage.USAGE_PATH, {"claudeUsage": {"seenAt": now - 10}})
            self.assertFalse(usage_fetch.maybe_spawn(now))
            os.remove(usage.USAGE_PATH)
            self.assertTrue(usage_fetch.maybe_spawn(now))
            self.assertEqual(popen.call_count, 1)
            self.assertIn("usage-refresh", popen.call_args.args[0])
            with open(usage_fetch.LOCK_PATH, "w", encoding="utf-8") as f:
                f.write("x")
            self.assertFalse(usage_fetch.maybe_spawn(now))
            self.assertEqual(popen.call_count, 1)

    def test_record_and_snapshot(self):
        """寫入後快照要有模型額度；重置時間已過的視窗用量未知。"""
        now = time.time()
        usage.record_usage_text({"five_hour": None, "seven_day": {"used": 45.0, "resetsAt": now + 86400},
                                 "models": {"Fable": {"used": 36.0, "resetsAt": now + 86400}, "Old": {"used": 9.0, "resetsAt": now - 10}}}, now)
        snap = usage.snapshot(now)
        models = {m["label"]: m for m in snap["claude"]["models"]}
        self.assertEqual(models["Fable"]["used"], 36.0)
        self.assertIsNone(models["Old"]["used"])
        self.assertEqual(snap["claude"]["seven_day"]["used"], 45.0)


# 併發測試的寫入端：每個程序用自己的來源連續回報 1、2、3…，另外穿插改 tryAt；argv：編號、次數、重置時間
_WRITER = """
import sys
from cockpit import usage
usage.LOCK_WAIT = 30  # 測的是不會互相蓋掉，不測等鎖逾時
no, times, reset = int(sys.argv[1]), int(sys.argv[2]), float(sys.argv[3])
for i in range(1, times + 1):
    usage.record_claude({"seven_day": {"used_percentage": i, "resets_at": reset}}, "sl:writer-%04d" % no)
    usage.mark_usage_try(i)
"""


class UsageCacheSafety(unittest.TestCase):
    """用量快取不會被清空，也不會被閒置視窗的舊數字蓋掉。"""
    IDLE, LIVE = "sl:aaaaaaaa-0079", "sl:bbbbbbbb-0094"

    def setUp(self):
        for p in (usage.USAGE_PATH, usage.BROKEN_PATH):
            if os.path.exists(p):
                os.remove(p)
        self.reset = time.time() + 3 * 86400
        gap = mock.patch.object(usage, "READ_GAP", 0.001)
        gap.start()
        self.addCleanup(gap.stop)

    def _report(self, used, source, reset=None):
        usage.record_claude({"seven_day": {"used_percentage": used, "resets_at": reset or self.reset}}, source)

    def _used(self):
        return usage.snapshot(time.time())["claude"]["seven_day"]["used"]

    def _raw(self):
        with open(usage.USAGE_PATH, "rb") as f:
            return f.read()

    def _line(self, now=None):
        now = now or time.time()
        return statusline._ANSI.sub("", statusline.line_usage(usage.snapshot(now), now, 200))

    def _failing_open(self, times):
        """讀用量快取時前 times 次失敗，其他檔案照常。"""
        real, left = open, [times]

        def fake(path, *a, **k):
            if os.path.abspath(str(path)) == os.path.abspath(usage.USAGE_PATH) and left[0] > 0:
                left[0] -= 1
                raise PermissionError(13, "另一個程序正在使用檔案")
            return real(path, *a, **k)
        return mock.patch("builtins.open", fake)

    def test_idle_old_number_after_sources_lost(self):
        """官方 95% 之後來源記錄不見了，閒置視窗重畫 79%：維持 95%；重畫幾次都一樣。"""
        self._report(79, self.IDLE)
        self._report(95, usage.OFFICIAL)
        store = common.read_json(usage.USAGE_PATH)
        del store["claudeSources"]
        common.write_json_atomic(usage.USAGE_PATH, store)
        for _ in range(3):
            self._report(79, self.IDLE)
            self.assertEqual(self._used(), 95)
        self.assertEqual(common.read_json(usage.USAGE_PATH)["claudeSources"][self.IDLE]["seven_day"]["used"], 79.0)

    def test_first_report_only_raises(self):
        """第一次回報比較高才採用；同一來源之後變低代表剛收到新回應，照樣採用。"""
        self._report(50, usage.OFFICIAL)
        self._report(60, self.LIVE)
        self.assertEqual(self._used(), 60)
        self._report(40, self.IDLE)
        self.assertEqual(self._used(), 60)
        self._report(41, self.IDLE)
        self.assertEqual(self._used(), 41)

    def test_real_drop_and_new_window(self):
        """用量真的降低：官方的低數字、同一視窗由高變低都馬上採用；重置時間較新的直接採用。"""
        self._report(95, self.LIVE)
        self._report(10, usage.OFFICIAL)
        self.assertEqual(self._used(), 10)
        self._report(12, self.LIVE)
        self.assertEqual(self._used(), 12)
        self._report(3, self.IDLE, self.reset + 7 * 86400)
        self.assertEqual(self._used(), 3)

    def test_read_fails_once(self):
        """讀檔失敗一次：重試後照常寫入，原有內容都在。"""
        self._report(95, usage.OFFICIAL)
        self._report(94, self.LIVE)
        with self._failing_open(1):
            self.assertTrue(usage.codex_scan_due(time.time(), 0))
        store = common.read_json(usage.USAGE_PATH)
        self.assertEqual(store["claude"]["seven_day"]["used"], 95.0)
        self.assertIn(self.LIVE, store["claudeSources"])
        self.assertIn("codexScanAt", store)

    def test_read_keeps_failing(self):
        """一直讀不到：每一種寫入都放棄，檔案一個位元組都不變；狀態列要說讀不到，不能寫成還沒有資料。"""
        self._report(95, usage.OFFICIAL)
        before, now = self._raw(), time.time()
        with self._failing_open(10 ** 6):
            self._report(79, self.IDLE)
            usage.record_usage_text({"seven_day": {"used": 1.0, "resetsAt": self.reset}, "models": {}}, now)
            usage.mark_usage_try(now)
            usage.mark_usage_unread(["x"])
            usage.record_agy({"groups": []}, now)
            usage.mark_agy_try(now)
            usage.record_codex((now, {"primary": None}))
            self.assertFalse(usage.codex_scan_due(now, 0))
            line = self._line()
        self.assertIn("用量快取讀不到", line)
        self.assertNotIn("待第一次回應", line)
        self.assertEqual(self._raw(), before)
        self.assertNotIn("讀不到", self._line())

    def test_missing_file_starts_empty(self):
        """檔案真的不存在：從空的開始，不當成錯誤，也不提示。"""
        self.assertIn("待第一次回應", self._line())
        self._report(12, self.LIVE)
        self.assertEqual(self._used(), 12)
        self.assertFalse(os.path.exists(usage.BROKEN_PATH))
        self.assertIsNone(usage.snapshot(time.time())["claude"]["notice"])

    def test_broken_content_is_kept_and_shown(self):
        """內容壞掉（半截、全是 0 位元組、不是物件）：提示、壞檔留著、重建後恢復寫入；提示過半小時消失。"""
        for bad in (b'{"claude": {"seven_day"', b"\0" * 64, b"[1, 2]", b""):
            with open(usage.USAGE_PATH, "wb") as f:
                f.write(bad)
            self.assertIn("用量快取內容壞掉", self._line())
            self.assertEqual(self._raw(), bad)
            self._report(94, self.LIVE)
            with open(usage.BROKEN_PATH, "rb") as f:
                self.assertEqual(f.read(), bad)
            self.assertEqual(self._used(), 94)
            self.assertIn("用量紀錄曾損壞，已重建", self._line())
            self.assertNotIn("已重建", self._line(time.time() + usage.REBUILT_NOTICE + 60))

    def test_lock_busy_gives_up(self):
        """別的程序一直占著鎖：等到上限就放棄這次寫入，內容不變；放開後照常。"""
        self._report(95, usage.OFFICIAL)
        before = self._raw()
        with common.file_lock(usage.STORE_LOCK, 1) as got, mock.patch.object(usage, "LOCK_WAIT", 0.05):
            self.assertTrue(got)
            self._report(96, usage.OFFICIAL)
        self.assertEqual(self._raw(), before)
        self._report(96, usage.OFFICIAL)
        self.assertEqual(self._used(), 96)

    def test_many_processes_lose_nothing(self):
        """6 個程序各回報 25 次，同時有人一直在讀：每個來源的最後數字與原有的官方資料都在。"""
        self._report(90, usage.OFFICIAL)
        usage.record_agy({"groups": [{"name": "keep"}]}, 1)
        env = {**os.environ, "HALEY_COCKPIT_DATA": common.DATA_DIR, "PYTHONPATH": os.path.dirname(os.path.dirname(os.path.abspath(usage.__file__)))}
        procs = [subprocess.Popen([sys.executable, "-X", "utf8", "-B", "-c", _WRITER, str(n), "25", str(self.reset)], env=env)
                 for n in range(6)]
        while any(p.poll() is None for p in procs):
            common.read_json(usage.USAGE_PATH)
            time.sleep(0.002)
        self.assertEqual([p.returncode for p in procs], [0] * 6)
        store = common.read_json(usage.USAGE_PATH)
        self.assertEqual({k: v["seven_day"]["used"] for k, v in store["claudeSources"].items()}, {"sl:writer-%04d" % n: 25.0 for n in range(6)})
        self.assertIn("seven_day", store["claude"])
        self.assertEqual(store["claudeUsage"]["tryAt"], 25)
        self.assertEqual(store["agy"]["groups"], [{"name": "keep"}])
        self.assertFalse(os.path.exists(usage.BROKEN_PATH))


class Numbering(unittest.TestCase):
    def test_stable_order_by_start_time(self):
        """編號依啟動時間排，與狀態無關；同時啟動時依程序編號。"""
        rows = [{"pid": 3, "startedAt": 300, "tool": "claude", "title": "丙", "slug": "", "state": "running"},
                {"pid": 1, "startedAt": 100, "tool": "codex", "title": "甲", "project": "p", "state": "idle"},
                {"pid": 2, "startedAt": 100, "tool": "claude", "title": "乙", "slug": "", "state": "idle"}]
        board.number_rows(rows)
        self.assertEqual([(r["no"], r["pid"]) for r in rows], [(1, 1), (2, 2), (3, 3)])

    def test_tab_title_candidates(self):
        """切換程式比對用的分頁名稱：有標題用標題；新 session 沒有標題時分頁固定叫 Claude Code；Codex 可能接「 | 專案」。"""
        self.assertEqual(board.tab_titles({"tool": "claude", "title": "整理文件", "slug": "p-8e"}), ["整理文件"])
        self.assertEqual(board.tab_titles({"tool": "claude", "title": "p-8e", "slug": "p-8e"}), ["Claude Code"])
        self.assertEqual(board.tab_titles({"tool": "codex", "title": "審查", "project": "alpha"}), ["審查", "審查 | alpha"])


class StatusLine(unittest.TestCase):
    ROWS = [{"no": i + 1, "id": f"s{i}", "state": st, "terminal": name}
            for i, (st, name) in enumerate([("running", "整理文件與設定的長名稱"), ("idle", "甲專案 交易所"), ("idle", "乙專案 流量監控"),
                                            ("stalled", "新 session"), ("idle", "系統診斷"), ("idle", "中控台"), ("idle", "Codex 審查"), ("idle", "Codex 規範")])]

    def test_list_numbers_names_and_current(self):
        """每格「編號:狀態點 名稱」，本 session 加粗，寬度放得下時 8 個都列出。"""
        text = statusline.line_list(self.ROWS, "s1", 200)
        plain = statusline._ANSI.sub("", text)
        self.assertTrue(plain.startswith("1:● "))
        self.assertIn("4:▲ ", plain)
        self.assertIn("8:○ ", plain)
        self.assertLessEqual(statusline.visible_width(text), 200)
        self.assertIn(statusline.BOLD, text)

    def test_list_collapses_when_narrow(self):
        """太窄時只列放得下的前幾個，其餘收成 +N，而且不超過寬度。"""
        text = statusline.line_list(self.ROWS, "s0", 60)
        self.assertLessEqual(statusline.visible_width(text), 60)
        self.assertRegex(statusline._ANSI.sub("", text), r"\+\d+$")

    def test_usage_line_fits_any_width(self):
        """帳號用量行（含 Fable）依寬度挑放得下的版本。"""
        now = 1_000_000.0
        snap = {"claude": {"five_hour": {"used": 11.0, "resetsAt": now + 7000}, "seven_day": {"used": 45.0, "resetsAt": now + 400000},
                           "models": [{"label": "Fable", "used": 36.0, "resetsAt": now + 400000}]},
                "codex": {"primary": {"used": 35.0, "resetsAt": now + 500000, "windowMinutes": 10080}, "secondary": None}}
        for cols in (220, 160, 130, 100):
            text = statusline.line_usage(snap, now, cols)
            self.assertLessEqual(statusline.visible_width(text), cols, cols)
            self.assertIn("Fable 7d", text)
        self.assertIn("後重置", statusline.line_usage(snap, now, 220))

    NOW = 1_000_000.0

    def _plain(self, snap):
        return statusline._ANSI.sub("", statusline.line_usage(snap, self.NOW, 300))

    def _win(self, used, minutes=None):
        w = {"used": used, "resetsAt": self.NOW + 7000}
        if minutes:
            w["windowMinutes"] = minutes
        return w

    def test_zero_window_is_hidden_but_others_stay(self):
        """用量原始值剛好是 0（0 或 0.0）的視窗不顯示，其他視窗照舊：Claude 5h、Codex 5h 是 0，7d、Fable 與 Codex 7d 有值。"""
        for zero in (0, 0.0):
            snap = {"claude": {"five_hour": self._win(zero), "seven_day": self._win(45.0),
                               "models": [{"label": "Fable", "used": 36.0, "resetsAt": self.NOW + 9000}]},
                    "codex": {"primary": self._win(zero, 300), "secondary": self._win(35.0, 10080)}}
            plain = self._plain(snap)
            self.assertNotIn("5h", plain, repr(zero))
            self.assertIn("Claude 7d", plain)
            self.assertIn("45%", plain)
            self.assertIn("Fable 7d", plain)
            self.assertIn("Codex 7d", plain)
            self.assertIn("35%", plain)

    def test_fraction_below_one_percent_is_still_shown(self):
        """0.4 不是 0：畫面上寫 0%，視窗照樣顯示。"""
        snap = {"claude": {"five_hour": self._win(0.4), "seven_day": self._win(1.0),
                           "models": [{"label": "Fable", "used": 0.4, "resetsAt": self.NOW + 9000}]},
                "codex": {"primary": self._win(0.4, 300), "secondary": None}}
        plain = self._plain(snap)
        self.assertRegex(plain, r"Claude 5h \S+ 0% \S+  7d \S+ 1% \S+  Fable 7d \S+ 0% \S+ │ Codex 5h \S+ 0% \S+$")

    def test_null_window_still_shows_reset(self):
        """used 是 null（重置後還沒有新數字）不算 0，照舊顯示「已重置」；同組的 0 照樣隱藏。"""
        snap = {"claude": {"five_hour": self._win(None), "seven_day": self._win(0), "models": []},
                "codex": {"primary": self._win(None, 300), "secondary": self._win(0, 10080)}}
        plain = self._plain(snap)
        self.assertEqual(plain, "Claude 5h 已重置 │ Codex 5h 已重置")

    def test_claude_group_all_zero_drops_group_name(self):
        """Claude 的 5h、7d、模型額度全部是 0：整段「Claude …」拿掉，其他組不受影響；也不寫「用量待第一次回應」。"""
        snap = {"claude": {"five_hour": self._win(0), "seven_day": self._win(0.0),
                           "models": [{"label": "Fable", "used": 0, "resetsAt": self.NOW + 9000}]},
                "codex": {"primary": self._win(12.0, 300), "secondary": None}}
        plain = self._plain(snap)
        self.assertNotIn("Claude", plain)
        self.assertNotIn("Fable", plain)
        self.assertNotIn("待第一次回應", plain)
        self.assertRegex(plain, r"^Codex 5h \S+ 12% \S+$")

    def test_codex_group_all_zero_drops_group_name(self):
        """Codex 兩個視窗都是 0：連「Codex」一起拿掉。"""
        snap = {"claude": {"five_hour": self._win(5.0)},
                "codex": {"primary": self._win(0, 300), "secondary": self._win(0, 10080)}}
        plain = self._plain(snap)
        self.assertNotIn("Codex", plain)
        self.assertIn("Claude 5h", plain)

    def test_no_claude_data_still_waits_for_first_response(self):
        """完全沒有 Claude 資料（不是「資料是 0」）：照舊寫「用量待第一次回應」。"""
        for claude in ({}, None, {"five_hour": None, "seven_day": None, "models": []}):
            self.assertEqual(self._plain({"claude": claude}), "Claude 用量待第一次回應", repr(claude))

    def test_everything_zero_gives_empty_line_at_every_width(self):
        """全部視窗都是 0：用量行沒有內容（任何寬度都一樣）。"""
        snap = {"claude": {"five_hour": self._win(0), "seven_day": self._win(0), "models": []},
                "codex": {"primary": self._win(0, 300), "secondary": self._win(0, 10080)}}
        for cols in (300, 120, 60):
            self.assertEqual(statusline.line_usage(snap, self.NOW, cols), "", cols)

    def test_main_prints_no_usage_line_when_everything_is_zero(self):
        """全部是 0 時第 1 行不印（不留空白行，只剩第 2 行）；有數字時第 1 行照印。"""
        zero = {"claude": {"five_hour": self._win(0), "seven_day": self._win(0), "models": []}, "codex": None}
        shown = {"claude": {"five_hour": self._win(7.0), "seven_day": self._win(0), "models": []}, "codex": None}

        class FakeStdin:
            buffer = io.BytesIO(b"{}")

        def run(snap):
            FakeStdin.buffer = io.BytesIO(b"{}")
            result = {"now": self.NOW, "usage": snap, "counts": {}, "sessions": []}
            out = io.StringIO()
            with mock.patch.object(sys, "argv", ["statusline.py"]), mock.patch.object(sys, "stdin", FakeStdin), \
                    mock.patch.object(sys, "stdout", out), mock.patch.object(statusline.usage, "record_claude"), \
                    mock.patch.object(statusline.usage, "record_session_ctx", return_value={}), \
                    mock.patch.object(statusline.board, "collect", return_value=result):
                statusline.main()
            return out.getvalue().splitlines()

        lines = run(zero)
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith("session 0"), lines)
        lines = run(shown)
        self.assertEqual(len(lines), 2, lines)
        self.assertIn("Claude 5h", statusline._ANSI.sub("", lines[0]))


def _jl(path, rows, mode="a"):
    with open(path, mode, encoding="utf-8", newline="\n") as f:
        for o in rows:
            f.write(json.dumps(o, ensure_ascii=False) + "\n")


def _iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def wf_assistant(ts, rid, out, tool=None, stop="tool_use"):
    content = [{"type": "tool_use", "name": tool}] if tool else [{"type": "text", "text": "好"}]
    return {"type": "assistant", "timestamp": _iso(ts), "requestId": rid,
            "message": {"id": rid, "stop_reason": stop, "usage": {"output_tokens": out}, "content": content}}


def wf_user(ts, ends=False):
    o = {"type": "user", "timestamp": _iso(ts), "message": {"content": "x"}}
    if ends:
        o["toolEndsTurn"] = True
    return o


class Workflows(unittest.TestCase):
    NOW = 1_800_000_000.0

    def setUp(self):
        os.makedirs(common.CACHE_DIR, exist_ok=True)
        self.root = tempfile.mkdtemp(prefix="wf-")
        self.parent = os.path.join(self.root, "sess-1.jsonl")
        self.run_id = "wf-test-" + self._testMethodName
        self.base = os.path.join(self.root, "sess-1", "subagents", "workflows")
        self.run_dir = os.path.join(self.base, self.run_id)
        os.makedirs(self.run_dir)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)
        for rid in (self.run_id, "wf-old"):
            try:
                os.remove(os.path.join(common.CACHE_DIR, f"wf-{rid}.json"))
            except OSError:
                pass

    def _agent(self, aid, desc, phase, rows=None, mtime=None, run_dir=None):
        d = run_dir or self.run_dir
        meta = os.path.join(d, f"agent-{aid}.meta.json")
        with open(meta, "w", encoding="utf-8") as f:
            json.dump({"agentType": "general-purpose", "description": desc, "workflowPhase": phase}, f, ensure_ascii=False)
        if rows is not None:
            _jl(os.path.join(d, f"agent-{aid}.jsonl"), rows, "w")
        if mtime is not None:
            # run 之間的新舊看檔案修改時間，測試要自己控制，不能讓它跟著真實時間走
            for name in os.listdir(d):
                os.utime(os.path.join(d, name), (mtime, mtime))

    def _scan(self, now=None, stall=600):
        return workflows.scan_run(self.run_dir, self.parent, now or self.NOW, stall)

    def test_agent_states(self):
        """結束回合的工具結果＝完成；最近有動靜＝執行中；太久沒動靜＝停滯；還沒開始寫紀錄＝待開始；依開始時間排、未開始的在最後。"""
        n = self.NOW
        self._agent("d", "做完的", "盤點", [wf_user(n - 500), wf_assistant(n - 480, "r1", 40, "Read"), wf_user(n - 470, ends=True)])
        self._agent("r", "進行中的", "盤點", [wf_user(n - 100), wf_assistant(n - 20, "r2", 30, "Grep")])
        self._agent("s", "卡住的", "彙整", [wf_user(n - 4000), wf_assistant(n - 3900, "r3", 5, "Bash")])
        self._agent("p", "還沒開始的", "彙整")
        for name, age in (("agent-d.jsonl", 470), ("agent-r.jsonl", 20), ("agent-s.jsonl", 3900)):
            os.utime(os.path.join(self.run_dir, name), (n - age, n - age))
        run = self._scan()
        by = {a["id"]: a for a in run["agents"]}
        self.assertEqual({k: v["state"] for k, v in by.items()}, {"d": "done", "r": "running", "s": "stalled", "p": "pending"})
        self.assertEqual(run["counts"], {"done": 1, "running": 1, "stalled": 1, "pending": 1})
        self.assertEqual((run["total"], run["state"]), (4, "running"))
        self.assertEqual([a["id"] for a in run["agents"]], ["s", "d", "r", "p"])
        self.assertAlmostEqual(by["d"]["seconds"], 30, delta=1)
        self.assertAlmostEqual(by["r"]["seconds"], 100, delta=1)
        self.assertEqual((by["d"]["tools"], by["d"]["lastTool"], by["d"]["outputTokens"]), (1, "Read", 40))
        self.assertEqual(by["r"]["phase"], "盤點")
        self.assertEqual(by["p"]["seconds"], 0)

    def test_all_done_run_has_end_time_and_no_row_summary(self):
        """全部完成的 run 狀態是 done、有結束時間；總覽每列的進度只看還沒跑完的 run。"""
        n = self.NOW
        self._agent("a", "甲", "盤點", [wf_user(n - 300), wf_user(n - 200, ends=True)], mtime=n - 200)
        run = self._scan()
        self.assertEqual(run["state"], "done")
        self.assertAlmostEqual(run["endedAt"], n - 200, delta=1)
        self.assertIsNone(workflows.row_summary([run]))

    def test_launch_name_and_summary_come_from_parent_transcript(self):
        """名稱與說明在母 session 紀錄檔的 Workflow 工具結果裡。"""
        n = self.NOW
        _jl(self.parent, [{"type": "user", "message": {"content": "x"}},
                          {"type": "user", "toolUseResult": {"runId": self.run_id, "workflowName": "audit-demo", "summary": "稽核示範", "taskId": "wf-9"}}], "w")
        self._agent("a", "甲", "盤點", [wf_user(n - 10), wf_assistant(n - 5, "r1", 1)], mtime=n - 5)
        run = self._scan()
        self.assertEqual((run["name"], run["summary"], run["taskId"]), ("audit-demo", "稽核示範", "wf-9"))

    def test_launch_is_retried_after_a_minute(self):
        """工作流程剛開始時母紀錄檔還沒有啟動結果：先用 run 編號當名稱，隔一分鐘以上再翻一次。"""
        n = self.NOW
        _jl(self.parent, [{"type": "user", "message": {"content": "x"}}], "w")
        self._agent("a", "甲", "盤點", [wf_user(n - 10), wf_assistant(n - 5, "r1", 1)], mtime=n - 5)
        self.assertEqual(self._scan(n)["name"], self.run_id)
        _jl(self.parent, [{"type": "user", "toolUseResult": {"runId": self.run_id, "workflowName": "late-name", "summary": "", "taskId": "t"}}])
        self.assertEqual(self._scan(n + 10)["name"], self.run_id)
        self.assertEqual(self._scan(n + 61)["name"], "late-name")

    def test_output_tokens_deduplicated_and_parsing_incremental(self):
        """同一個請求拆成多列只算一次；紀錄檔追加後只讀新增的部分；寫到一半的列補完整才算。"""
        n = self.NOW
        self._agent("a", "甲", "盤點", [wf_user(n - 60), wf_assistant(n - 50, "r1", 5, "Read"), wf_assistant(n - 49, "r1", 12)], mtime=n - 49)
        first = self._scan(n)["agents"][0]
        self.assertEqual((first["outputTokens"], first["tools"]), (12, 1))
        p = os.path.join(self.run_dir, "agent-a.jsonl")
        _jl(p, [wf_assistant(n - 30, "r2", 7, "Grep")])
        second = self._scan(n)["agents"][0]
        self.assertEqual((second["outputTokens"], second["tools"], second["lastTool"]), (19, 2, "Grep"))
        full = json.dumps(wf_assistant(n - 10, "r3", 100, "Edit"), ensure_ascii=False)
        with open(p, "a", encoding="utf-8", newline="\n") as f:
            f.write(full[:30])
        self.assertEqual(self._scan(n)["agents"][0]["outputTokens"], 19)
        with open(p, "a", encoding="utf-8", newline="\n") as f:
            f.write(full[30:] + "\n")
        third = self._scan(n)["agents"][0]
        self.assertEqual((third["outputTokens"], third["tools"], third["lastTool"]), (119, 3, "Edit"))

    def test_collect_session_newest_first_and_row_summary(self):
        """一個 session 的多個 run 新的在前；總覽進度取最新一個還沒跑完的；沒有工作流程資料夾回傳空清單。"""
        n = self.NOW
        old_dir = os.path.join(self.base, "wf-old")
        os.makedirs(old_dir)
        self._agent("x", "舊的", "盤點", [wf_user(n - 9000), wf_user(n - 8000, ends=True)], mtime=n - 8000, run_dir=old_dir)
        self._agent("a", "新的", "盤點", [wf_user(n - 100), wf_assistant(n - 20, "r1", 3, "Read")], mtime=n - 20)
        runs = workflows.collect_session(self.parent, n, 600)
        self.assertEqual([r["runId"] for r in runs], [self.run_id, "wf-old"])
        s = workflows.row_summary(runs)
        self.assertEqual((s["name"], s["done"], s["total"], s["running"]), (self.run_id, 0, 1, 1))
        self.assertIsNone(workflows.row_summary(runs[1:]))
        self.assertEqual(len(workflows.collect_session(self.parent, n, 600, limit=1)), 1)
        self.assertEqual(workflows.collect_session(os.path.join(self.root, "none.jsonl"), n, 600), [])
        self.assertEqual(workflows.collect_session(None, n, 600), [])


class IsoTime(unittest.TestCase):
    def test_seven_digit_fraction_and_timezone(self):
        """Codex 的時間有 7 位小數，且要能換算時區。"""
        self.assertAlmostEqual(common.iso_to_epoch("2026-10-16T14:15:21.4441385Z"), 1792160121.4441385, places=3)
        self.assertEqual(common.iso_to_epoch("2026-10-16T22:15:21+08:00"), common.iso_to_epoch("2026-10-16T14:15:21Z"))
        self.assertIsNone(common.iso_to_epoch("不是時間"))


class Updater(unittest.TestCase):
    """v1.2.0 自動更新：判斷安裝方式、比版本、查新版（官方指令以假造取代）、狀態列啟動程式。"""

    def setUp(self):
        for p in (updater.STATE_PATH, updater.LAUNCHER_PATH):
            if os.path.exists(p):
                os.remove(p)
        self.cache = os.path.join(_DATA, "plugin-cache")
        self.env = mock.patch.dict(os.environ, {"CLAUDE_CODE_PLUGIN_CACHE_DIR": self.cache})
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def _plugin(self, root, version):
        os.makedirs(os.path.join(root, ".claude-plugin"), exist_ok=True)
        os.makedirs(os.path.join(root, "collector"), exist_ok=True)
        with open(os.path.join(root, ".claude-plugin", "plugin.json"), "w", encoding="utf-8") as f:
            json.dump({"name": "haley-cockpit", "version": version}, f)
        with open(os.path.join(root, "collector", "statusline.py"), "w", encoding="utf-8") as f:
            f.write("import sys\nprint('狀態列', sys.argv[1:])\n")

    def _market(self, version):
        mdir = os.path.join(_DATA, "market")
        os.makedirs(os.path.join(mdir, ".claude-plugin"), exist_ok=True)
        with open(os.path.join(mdir, ".claude-plugin", "marketplace.json"), "w", encoding="utf-8") as f:
            json.dump({"name": "haley-claude-mods", "plugins": [{"name": "haley-cockpit", "source": "./haley-cockpit"}]}, f)
        self._plugin(os.path.join(mdir, "haley-cockpit"), version)
        return mdir

    def test_install_kind(self):
        """快取\\<市集>\\haley-cockpit\\<版本> 是市集安裝；其他位置（手動部署、開發資料夾）是 local。"""
        root = os.path.join(self.cache, "haley-claude-mods", "haley-cockpit", "1.2.0")
        self.assertEqual(updater.install_kind(root), ("marketplace", "haley-claude-mods"))
        self.assertEqual(updater.install_kind(os.path.join(_DATA, "plugins-local", "haley-cockpit")), ("local", None))
        self.assertEqual(updater.install_kind(os.path.join(self.cache, "m", "other-plugin", "1.0.0")), ("local", None))

    def test_version_compare_is_numeric(self):
        self.assertGreater(updater.version_key("1.10.0"), updater.version_key("1.9.2"))
        self.assertEqual(updater.version_key("1.2.0"), (1, 2, 0))

    def test_local_install_never_checks(self):
        """從資料夾載入：就算要求檢查也不執行任何 claude 指令。"""
        root = os.path.join(_DATA, "plugins-local", "haley-cockpit")
        self._plugin(root, "1.2.0")
        with mock.patch.object(updater, "_run") as run:
            out = updater.startup(root, check=True)
        run.assert_not_called()
        self.assertEqual(out["kind"], "local")
        self.assertFalse(out["available"])

    def test_marketplace_newer_version_found_and_cached(self):
        """市集有較新版本就回 available；一小時內第二次不再向市集查。"""
        root = os.path.join(self.cache, "haley-claude-mods", "haley-cockpit", "1.2.0")
        self._plugin(root, "1.2.0")
        mdir = self._market("1.3.0")
        listing = json.dumps([{"name": "haley-claude-mods", "installLocation": mdir}])
        calls = []

        def fake(args):
            calls.append(args)
            return (0, listing, "") if args[:3] == ["plugin", "marketplace", "list"] else (0, "", "")

        with mock.patch.object(updater, "_run", side_effect=fake):
            out = updater.startup(root, check=True, now_ts=1000.0)
            again = updater.startup(root, check=True, now_ts=1000.0 + 60)
        self.assertTrue(out["available"])
        self.assertEqual(out["latest"], "1.3.0")
        self.assertTrue(again["available"])
        self.assertEqual(sum(1 for a in calls if a[:3] == ["plugin", "marketplace", "update"]), 1)

    def test_same_version_not_available(self):
        root = os.path.join(self.cache, "haley-claude-mods", "haley-cockpit", "1.3.0")
        self._plugin(root, "1.3.0")
        mdir = self._market("1.3.0")
        listing = json.dumps([{"name": "haley-claude-mods", "installLocation": mdir}])
        with mock.patch.object(updater, "_run", side_effect=lambda a: (0, listing if a[1] == "marketplace" and a[2] == "list" else "", "")):
            self.assertFalse(updater.startup(root, check=True)["available"])

    def test_launcher_runs_current_version(self):
        """狀態列啟動程式執行目前載入版本的 statusline.py，參數照傳；位置沒變就不重寫。"""
        root = os.path.join(self.cache, "haley-claude-mods", "haley-cockpit", "1.2.0")
        self._plugin(root, "1.2.0")
        self.assertTrue(updater.write_launcher(root))
        self.assertFalse(updater.write_launcher(root))
        import subprocess
        p = subprocess.run([sys.executable, "-X", "utf8", "-B", updater.LAUNCHER_PATH, "--list"], capture_output=True)
        self.assertEqual(p.returncode, 0, p.stderr.decode("utf-8", "replace"))
        self.assertIn("狀態列 ['--list']", p.stdout.decode("utf-8"))

    def test_version_info_reads_cache_and_check_forces(self):
        """/cockpit-version：不加 check 只讀紀錄、不執行指令；加 check 一小時內也重查。"""
        root = os.path.join(self.cache, "haley-claude-mods", "haley-cockpit", "1.3.0")
        self._plugin(root, "1.3.0")
        mdir = self._market("1.3.1")
        listing = json.dumps([{"name": "haley-claude-mods", "installLocation": mdir}])
        calls = []

        def fake(args):
            calls.append(args)
            return (0, listing, "") if args[:3] == ["plugin", "marketplace", "list"] else (0, "", "")

        updater.write_state(checkedAt=1000.0, marketplace="haley-claude-mods", latest="1.3.0")
        with mock.patch.object(updater, "_run", side_effect=fake):
            cached = updater.version_info(root, now_ts=1000.0 + 600)
            fresh = updater.version_info(root, check_now=True, now_ts=1000.0 + 660)
        self.assertEqual(cached["latest"], "1.3.0")
        self.assertFalse(cached["available"])
        self.assertEqual(cached["checkedAt"], 1000.0)
        self.assertEqual(fresh["latest"], "1.3.1")
        self.assertTrue(fresh["available"])
        self.assertTrue(fresh["checkedNow"])
        self.assertEqual(sum(1 for a in calls if a[:3] == ["plugin", "marketplace", "update"]), 1)

    def test_version_info_local_never_runs_commands(self):
        root = os.path.join(_DATA, "plugins-local", "haley-cockpit")
        self._plugin(root, "1.3.1")
        with mock.patch.object(updater, "_run") as run:
            out = updater.version_info(root, check_now=True)
        run.assert_not_called()
        self.assertEqual((out["kind"], out["installed"]), ("local", "1.3.1"))

    def test_apply_rejects_bad_marketplace_name(self):
        with mock.patch.object(updater, "_run") as run:
            self.assertFalse(updater.apply("a b; rm")["ok"])
        run.assert_not_called()


class Skills(unittest.TestCase):
    """v1.3.0 技能清單：只讀使用者層、入口資料夾層（Codex 層選配）的 SKILL.md 開頭欄位。"""

    def setUp(self):
        self.base = tempfile.mkdtemp(dir=_DATA)

    def _skill(self, folder, name, text):
        d = os.path.join(folder, name)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "SKILL.md"), "w", encoding="utf-8") as f:
            f.write(text)

    def test_parse_head_variants(self):
        self.assertEqual(skills.parse_head("---\nname: recall\ndescription: 接續主題\n---\n本文"), {"name": "recall", "description": "接續主題"})
        self.assertEqual(skills.parse_head('---\nname: "q"\ndescription: \'引號: 冒號\'\n---\n'), {"name": "q", "description": "引號: 冒號"})
        self.assertEqual(skills.parse_head("---\nname: m\ndescription: >\n  第一行\n  第二行\nother: x\n---\n")["description"], "第一行 第二行")
        self.assertEqual(skills.parse_head("沒有開頭欄位"), {})
        self.assertEqual(skills.parse_head("---\nname: 沒有結尾\n"), {})

    def test_only_user_and_entry_layers(self):
        """預設只列兩層；沒有 SKILL.md 的資料夾不列；Codex 層要明確打開。"""
        home = os.path.join(self.base, "home")
        user = os.path.join(home, ".claude", "skills")
        entry_root = os.path.join(self.base, "proj")
        self._skill(user, "recall", "---\nname: recall\ndescription: 重建現況\n---\n")
        os.makedirs(os.path.join(user, "synced"))  # 沒有 SKILL.md
        self._skill(os.path.join(entry_root, ".claude", "skills"), "deploy", "---\nname: deploy\n---\n")
        self._skill(os.path.join(home, ".agents", "skills"), "cx-a", "---\nname: cx-a\ndescription: Codex 用\n---\n")
        with mock.patch.object(common, "CLAUDE_DIR", os.path.join(home, ".claude")), \
                mock.patch.object(os.path, "expanduser", lambda p: home if p == "~" else p):
            out = skills.collect(entry_root)
            with_cx = skills.collect(entry_root, include_codex=True)
        self.assertEqual([(s["source"], s["name"]) for s in out["skills"]], [("user", "recall"), ("entry", "deploy")])
        self.assertIsNone(out["codexDir"])
        self.assertIsNone(out["agyDir"])
        self.assertEqual(out["skills"][1]["description"], "")
        self.assertEqual([s["source"] for s in with_cx["skills"]], ["user", "entry", "codex"])

    def test_agy_layer_off_by_default(self):
        """agy 層預設不讀：開關關時不掃描 ~/.gemini/config/skills，輸出沒有 agy 列、agyDir 是 None。"""
        home = os.path.join(self.base, "home_agy_off")
        self._skill(os.path.join(home, ".claude", "skills"), "alpha", "---\nname: alpha\n---\n")
        self._skill(os.path.join(home, ".gemini", "config", "skills"), "beta-agy", "---\nname: beta-agy\ndescription: 虛構的 agy skill\n---\n")
        scanned = []
        real_scan = skills.scan

        def spy(folder, source):
            scanned.append(source)
            return real_scan(folder, source)

        with mock.patch.object(common, "CLAUDE_DIR", os.path.join(home, ".claude")), \
                mock.patch.object(os.path, "expanduser", lambda p: home if p == "~" else p), \
                mock.patch.object(skills, "scan", spy):
            out = skills.collect(os.path.join(self.base, "proj_none"))
        self.assertNotIn("agy", scanned)
        self.assertIsNone(out["agyDir"])
        self.assertEqual([s["source"] for s in out["skills"]], ["user"])

    def test_agy_layer_read_when_enabled(self):
        """開關打開才讀 ~/.gemini/config/skills；沒有 SKILL.md 的資料夾不列；> 與 >- 開頭的多行描述都讀得到。"""
        home = os.path.join(self.base, "home_agy_on")
        agy = os.path.join(home, ".gemini", "config", "skills")
        self._skill(agy, "fake-one", "---\nname: fake-one\ndescription: >-\n  虛構的第一行\n  虛構的第二行\n---\n本文不讀\n")
        self._skill(agy, "fake-two", "---\nname: fake-two\ndescription: 單行描述\n---\n")
        os.makedirs(os.path.join(agy, "no-skill-md"))
        with mock.patch.object(common, "CLAUDE_DIR", os.path.join(home, ".claude")), \
                mock.patch.object(os.path, "expanduser", lambda p: home if p == "~" else p):
            out = skills.collect(os.path.join(self.base, "proj_none"), include_agy=True)
            both = skills.collect(os.path.join(self.base, "proj_none"), include_codex=True, include_agy=True)
        rows = [s for s in out["skills"] if s["source"] == "agy"]
        self.assertEqual(out["agyDir"], agy)
        self.assertEqual([(s["name"], s["folder"], s["description"]) for s in rows],
                         [("fake-one", "fake-one", "虛構的第一行 虛構的第二行"), ("fake-two", "fake-two", "單行描述")])
        self.assertTrue(all(s["error"] is None for s in rows))
        self.assertEqual(len(rows), 2)  # no-skill-md 沒有 SKILL.md，不算
        # Codex 與 agy 可同時打開，各自獨立：這裡只有 agy 資料夾有內容，Codex 資料夾不存在也不報錯
        self.assertTrue(both["codexDir"].endswith(os.path.join(".agents", "skills")))
        self.assertEqual([s["source"] for s in both["skills"]], ["agy", "agy"])

    def test_agy_dir_missing_no_error(self):
        """~/.gemini/config/skills 不存在（沒裝 agy）：不報錯，只是沒有 agy 的列。"""
        home = os.path.join(self.base, "home_agy_missing")
        self._skill(os.path.join(home, ".claude", "skills"), "alpha", "---\nname: alpha\n---\n")
        with mock.patch.object(common, "CLAUDE_DIR", os.path.join(home, ".claude")), \
                mock.patch.object(os.path, "expanduser", lambda p: home if p == "~" else p):
            out = skills.collect(os.path.join(self.base, "proj_none"), include_agy=True)
        self.assertEqual([s["source"] for s in out["skills"]], ["user"])
        self.assertTrue(out["agyDir"].endswith(os.path.join("config", "skills")))

    def test_agy_project_layer(self):
        """agy 專案層：從入口資料夾往上到 repo 根目錄為止，近的在前，四種資料夾名稱都認；根目錄以上的不讀。"""
        home = os.path.join(self.base, "home_agy_project")
        outer = os.path.join(self.base, "outer")
        repo = os.path.join(outer, "repo")
        entry = os.path.join(repo, "sub", "deep")
        os.makedirs(entry)
        os.makedirs(os.path.join(repo, ".git"))
        near, top, alt = os.path.join(entry, ".agents", "skills"), os.path.join(repo, ".agents", "skills"), os.path.join(repo, "_agent", "skills")
        self._skill(near, "same-name", "---\nname: same-name\ndescription: 近的\n---\n")
        self._skill(top, "same-name", "---\nname: same-name\ndescription: 根目錄的\n---\n")
        self._skill(alt, "alt-name", "---\nname: alt-name\n---\n")
        self._skill(os.path.join(outer, ".agents", "skills"), "outside", "---\nname: outside\n---\n")
        with mock.patch.object(common, "CLAUDE_DIR", os.path.join(home, ".claude")), \
                mock.patch.object(os.path, "expanduser", lambda p: home if p == "~" else p):
            out = skills.collect(entry, include_agy=True)
            off = skills.collect(entry)
        self.assertEqual(out["agyProjectDirs"], [near, top, alt])
        self.assertEqual([(s["dir"], s["name"], s["description"]) for s in out["skills"] if s["source"] == "agyProject"],
                         [(near, "same-name", "近的"), (top, "same-name", "根目錄的"), (alt, "alt-name", "")])
        self.assertIsNone(off["agyProjectDirs"])
        self.assertEqual(off["skills"], [])

    def test_agy_project_layer_outside_repo(self):
        """不在 repo 內：只看入口資料夾，不往上找；worktree 的 .git 是檔案，也算 repo 根目錄。"""
        outer = os.path.join(self.base, "plain")
        entry = os.path.join(outer, "work")
        os.makedirs(entry)
        up = os.path.join(outer, ".agents", "skills")
        self._skill(up, "up", "---\nname: up\n---\n")
        self.assertEqual(skills.agy_project_dirs(entry), [])
        own = os.path.join(entry, ".agents", "skills")
        os.makedirs(own)
        self.assertEqual(skills.agy_project_dirs(entry), [own])
        with open(os.path.join(outer, ".git"), "w", encoding="utf-8") as f:
            f.write("gitdir: x\n")
        self.assertEqual(skills.agy_project_dirs(entry), [own, up])
        self.assertEqual(skills.agy_project_dirs(None), [])

    def test_agy_builtin_layer(self):
        """agy 內建：打開選配才讀 ~/.gemini/antigravity-cli/builtin/skills；資料夾不存在時不報錯。"""
        home = os.path.join(self.base, "home_agy_builtin")
        root = os.path.join(self.base, "proj_none")
        folder = os.path.join(home, ".gemini", "antigravity-cli", "builtin", "skills")
        with mock.patch.object(common, "CLAUDE_DIR", os.path.join(home, ".claude")), \
                mock.patch.object(os.path, "expanduser", lambda p: home if p == "~" else p):
            missing = skills.collect(root, include_agy=True)
            self._skill(folder, "fake-builtin", "---\nname: fake-builtin\ndescription: 虛構的內建技能\n---\n")
            out = skills.collect(root, include_agy=True)
            off = skills.collect(root)
        self.assertEqual((missing["agyBuiltinDir"], missing["skills"]), (folder, []))
        self.assertEqual([(s["source"], s["name"], s["description"]) for s in out["skills"]], [("agyBuiltin", "fake-builtin", "虛構的內建技能")])
        self.assertIsNone(off["agyBuiltinDir"])
        self.assertEqual(off["skills"], [])

    def test_entry_same_as_user_not_listed_twice(self):
        home = os.path.join(self.base, "home2")
        self._skill(os.path.join(home, ".claude", "skills"), "a", "---\nname: a\n---\n")
        with mock.patch.object(common, "CLAUDE_DIR", os.path.join(home, ".claude")):
            out = skills.collect(home)
        self.assertEqual(len(out["skills"]), 1)


if __name__ == "__main__":
    unittest.main()
