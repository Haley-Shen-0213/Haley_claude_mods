# 路徑： collector\tests\test_codex_turns.py
# Codex 回合時間軸的單元測試：在暫存資料夾造虛構的 rollout 檔，涵蓋回合切分、token 加總、重複回報、壓縮請求、中斷、執行中、
# 重播的舊回合、增量解析、快取不含內文、找不到 session 與 cockpit_cli turns --tool codex。
# 用法：python -X utf8 -B -m unittest discover -s collector/tests -v（在 haley-cockpit 資料夾下執行）
import atexit
import io
import json
import os
import shutil
import sys
import tempfile
import time
import unittest

# 在匯入收集程式之前，把它的資料資料夾導到暫存區（其他測試檔先設定過就沿用，由設定的那一方清掉）
if not os.environ.get("HALEY_COCKPIT_DATA"):
    _OWN = tempfile.mkdtemp(prefix="haley-cockpit-test-")
    os.environ["HALEY_COCKPIT_DATA"] = _OWN
    atexit.register(shutil.rmtree, _OWN, True)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from unittest import mock  # noqa: E402

import cockpit_cli  # noqa: E402
from cockpit import codex_sessions, common  # noqa: E402

T0 = 1_800_000_000
S1 = "33333333-aaaa-7bbb-8ccc-0000000000c1"
S2 = "44444444-aaaa-7bbb-8ccc-0000000000c2"
SECRET = "虛構內文不得出現在快取"


def line(kind, t, **payload):
    return {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t)), "type": kind, "payload": payload}


def started(t, **extra):
    return line("event_msg", t, type="task_started", **extra)


def ended(t, kind="task_complete", **extra):
    return line("event_msg", t, type=kind, last_agent_message=SECRET, **extra)


def tokens(t, out, inp, total):
    return line("event_msg", t, type="token_count", info={"last_token_usage": {"input_tokens": inp, "output_tokens": out},
                                                          "total_token_usage": {"total_tokens": total}})


def record(t, out, inp):
    return line("token_usage_record", t, usage={"input_tokens": inp, "output_tokens": out})


def tool(t, kind="function_call"):
    return line("response_item", t, type=kind, name="shell", arguments=SECRET, input=SECRET)


def message(t):
    return line("response_item", t, type="message", role="user", content=[{"type": "input_text", "text": SECRET}])


class CodexTurns(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="codex-turns-test-")
        patch = mock.patch.object(codex_sessions, "SESSIONS_DIR", self.root)
        patch.start()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.addCleanup(patch.stop)
        self.addCleanup(self.drop_cache)

    def drop_cache(self):
        for sid in (S1, S2):
            try:
                os.remove(os.path.join(common.CACHE_DIR, f"codex-{sid}.json"))
            except OSError:
                pass

    def write(self, rows, mode="w", tail=""):
        folder = os.path.join(self.root, "2027", "01", "15")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, f"rollout-2027-01-15T08-00-00-{S1}.jsonl"), mode, encoding="utf-8", newline="\n") as f:
            for o in rows:
                f.write(json.dumps(o, ensure_ascii=False) + "\n")
            f.write(tail)

    def rows(self, now=T0 + 9999):
        return codex_sessions.turns_for(S1, now)

    def test_turn_split_and_sums(self):
        """task_started 開始一回合；工具＝名稱結尾是 _call 的項目；結束後的事件不延長時間；中斷與錯誤各自標示。"""
        self.write([message(T0 - 1), started(T0), message(T0), record(T0 + 4, 50, 1000), tokens(T0 + 4, 50, 1000, 1050), tool(T0 + 5),
                    tool(T0 + 6, "custom_tool_call"), line("response_item", T0 + 7, type="function_call_output", output=SECRET),
                    record(T0 + 9, 30, 1200), tokens(T0 + 9, 30, 1200, 2280), ended(T0 + 10), line("event_msg", T0 + 60, type="thread_settings_applied"),
                    started(T0 + 100), line("event_msg", T0 + 101, type="error", message=SECRET), ended(T0 + 130, "turn_aborted")])
        a, b = self.rows()
        self.assertEqual(a, {"index": 1, "start": T0, "seconds": 10, "calls": 2, "outputTokens": 80, "inputTokens": 2200, "tools": 2,
                             "interrupted": False, "error": False, "queued": False, "running": False})
        self.assertEqual((b["index"], b["seconds"], b["calls"], b["interrupted"], b["error"]), (2, 30, 0, True, True))

    def test_records_win_over_token_count(self):
        """有每次請求的紀錄就以它為準（多出的那次是壓縮對話）；哪一種先寫入都一樣。"""
        self.write([started(T0), tokens(T0 + 1, 5, 10, 15), record(T0 + 1, 5, 10), record(T0 + 2, 100, 400), tokens(T0 + 3, 7, 20, 42),
                    record(T0 + 3, 7, 20), ended(T0 + 4)])
        row = self.rows()[0]
        self.assertEqual((row["calls"], row["outputTokens"], row["inputTokens"]), (3, 112, 430))

    def test_token_count_only(self):
        """舊格式只有 token_count：累計沒變的重複回報不算第二次。"""
        self.write([started(T0), tokens(T0 + 1, 5, 10, 15), tokens(T0 + 2, 5, 10, 15), tokens(T0 + 3, 7, 20, 42), ended(T0 + 4)])
        row = self.rows()[0]
        self.assertEqual((row["calls"], row["outputTokens"], row["inputTokens"]), (2, 12, 30))

    def test_running_and_incremental(self):
        """還沒結束的最後一回合算到現在；追加的行接著解析，寫到一半的行留到下次。"""
        half = '{"timestamp": "2027-01-15T08:00:05Z", "type": "resp'
        self.write([started(T0), record(T0 + 1, 5, 10)], tail=half)
        row = self.rows(T0 + 50)[0]
        self.assertEqual((row["running"], row["seconds"], row["calls"]), (True, 50, 1))
        path = os.path.join(self.root, "2027", "01", "15", f"rollout-2027-01-15T08-00-00-{S1}.jsonl")
        with open(path, "rb+") as f:
            f.truncate(os.path.getsize(path) - len(half))
        self.write([tool(T0 + 5), ended(T0 + 8), started(T0 + 20)], mode="a")
        with mock.patch.object(codex_sessions, "_new_state", wraps=codex_sessions._new_state) as fresh:
            rows = self.rows(T0 + 25)
        fresh.assert_not_called()
        self.assertEqual([(r["running"], r["seconds"], r["tools"]) for r in rows], [(False, 8, 1), (True, 5, 0)])

    def test_replayed_turn_keeps_own_time(self):
        """分出來的 session 重播舊回合：每行時間戳都一樣，時間看事件自己的 started_at 與 duration_ms。"""
        self.write([started(T0 + 900, started_at=T0), ended(T0 + 900, started_at=T0, completed_at=T0 + 307, duration_ms=307142)])
        row = self.rows()[0]
        self.assertEqual(row["start"], T0)
        self.assertAlmostEqual(row["seconds"], 307.142, places=2)

    def test_old_turns_dropped_but_numbered(self):
        self.write([x for i in range(3) for x in (started(T0 + i * 10), ended(T0 + i * 10 + 5))])
        with mock.patch.object(codex_sessions, "MAX_TURNS", 2):
            self.assertEqual([r["index"] for r in self.rows()], [2, 3])

    def run_cli(self, sid):
        out = io.StringIO()
        out.reconfigure = lambda **kw: None
        with mock.patch.object(sys, "argv", ["cockpit_cli.py", "turns", "--tool", "codex", "--session", sid]), mock.patch.object(sys, "stdout", out):
            cockpit_cli.main()
        return json.loads(out.getvalue())

    def test_cli_and_no_content(self):
        """命令列輸出與快取都沒有內文；找不到或 id 格式不對時回錯誤訊息，不中斷。"""
        self.write([started(T0), message(T0), tool(T0 + 1), record(T0 + 2, 5, 10), ended(T0 + 3)])
        out = self.run_cli(S1)
        self.assertEqual((out["tool"], [t["calls"] for t in out["turns"]]), ("codex", [1]))
        self.assertIn("tzOffset", out)
        with open(os.path.join(common.CACHE_DIR, f"codex-{S1}.json"), encoding="utf-8") as f:
            self.assertNotIn(SECRET, f.read() + json.dumps(out, ensure_ascii=False))
        for bad in (S2, "../" + S1, "*"):
            missing = self.run_cli(bad)
            self.assertEqual(missing["turns"], [])
            self.assertIn("找不到", missing["error"])


if __name__ == "__main__":
    unittest.main()
