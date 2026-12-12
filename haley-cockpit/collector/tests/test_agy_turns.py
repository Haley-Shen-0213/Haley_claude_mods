# 路徑： collector\tests\test_agy_turns.py
# agy（Antigravity CLI）回合與 context 的單元測試：在暫存資料夾造虛構的步驟紀錄（brain\<對話 id>\.system_generated\logs\transcript.jsonl），
# 涵蓋回合切分、token 加總、不照順序寫入的步驟、執行中回合、增量解析、檔案變短重來、快取不含內文、總覽列與 cockpit_cli turns。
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
from cockpit import agy_sessions, common  # noqa: E402

T0 = 1_800_000_000
C1 = "11111111-aaaa-4bbb-8ccc-0000000000a1"
C2 = "22222222-aaaa-4bbb-8ccc-0000000000a2"
SECRET = "虛構內文不得出現在快取"


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def step(idx, kind, t, source="MODEL", status="DONE", tokens=None, tools=0):
    """一個虛構步驟：欄位照真實步驟紀錄的頂層鍵；content、thinking 放虛構字串，用來確認不會被擷取。"""
    o = {"step_index": idx, "source": source, "type": kind, "status": status, "created_at": iso(t),
         "content": SECRET, "thinking": SECRET}
    if tokens:
        o["input_tokens"], o["cache_read_tokens"], o["output_tokens"] = tokens
    if tools:
        o["tool_calls"] = [{"name": "read_file", "args": {"path": SECRET}} for _ in range(tools)]
    return o


def user(idx, t):
    return step(idx, "USER_INPUT", t, source="USER_EXPLICIT")


TWO_TURNS = [
    user(0, T0),
    step(1, "PLANNER_RESPONSE", T0 + 5, tokens=(1000, 0, 50), tools=2),
    step(2, "GENERIC", T0 + 6),
    step(3, "GENERIC", T0 + 7),
    step(4, "PLANNER_RESPONSE", T0 + 20, tokens=(200, 1000, 30)),
    user(5, T0 + 100),
    step(6, "CHECKPOINT", T0 + 101, source="SYSTEM", tokens=(400, 0, 10)),
    step(7, "PLANNER_RESPONSE", T0 + 110, tokens=(300, 1500, 70), tools=1),
    step(8, "GENERIC", T0 + 111, status="ERROR"),
    step(9, "ERROR_MESSAGE", T0 + 130, source="SYSTEM", status="ERROR"),
]


class AgyTurns(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="agy-turns-test-")
        self.patch = mock.patch.object(agy_sessions, "AGY_DIR", self.root)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        shutil.rmtree(self.root, ignore_errors=True)
        for cid in (C1, C2):
            try:
                os.remove(os.path.join(common.CACHE_DIR, f"agy-steps-{cid}.json"))
            except OSError:
                pass

    def path(self, cid=C1):
        return os.path.join(self.root, "brain", cid, ".system_generated", "logs", "transcript.jsonl")

    def write(self, steps, cid=C1, mode="w", tail=""):
        p = self.path(cid)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, mode, encoding="utf-8", newline="\n") as f:
            for o in steps:
                f.write(json.dumps(o, ensure_ascii=False) + "\n")
            f.write(tail)

    def analyze(self, cid=C1):
        return agy_sessions.analyze_steps(agy_sessions.transcript_path(cid), cid)

    def test_turn_split_and_token_sums(self):
        """使用者輸入開始一回合；呼叫數＝模型回應數、工具＝tool_calls 筆數、token 是帶 token 欄位的步驟加總；context 取最後一次模型回應。"""
        self.write(TWO_TURNS)
        st = self.analyze()
        rows = agy_sessions.turn_rows(st, False, T0 + 999)
        self.assertEqual(len(rows), 2)
        a, b = rows
        self.assertEqual((a["index"], a["start"], a["seconds"], a["calls"], a["steps"], a["tools"]), (1, T0, 20, 2, 4, 2))
        self.assertEqual((a["outputTokens"], a["inputTokens"], a["error"], a["running"]), (80, 2200, False, False))
        self.assertEqual((b["index"], b["start"], b["seconds"], b["calls"], b["steps"], b["tools"]), (2, T0 + 100, 30, 1, 4, 1))
        self.assertEqual((b["outputTokens"], b["inputTokens"], b["error"]), (80, 2200, True))
        self.assertEqual(set(a), {"index", "start", "seconds", "calls", "steps", "outputTokens", "inputTokens", "tools",
                                  "interrupted", "error", "queued", "running"})
        self.assertEqual((st["ctxTokens"], st["ctxTs"]), (1800, T0 + 110))

    def test_cache_holds_numbers_only(self):
        """快取只存數字與時間：content、thinking、tool_calls 的內容都不寫進去。"""
        self.write(TWO_TURNS)
        self.analyze()
        with open(os.path.join(common.CACHE_DIR, f"agy-steps-{C1}.json"), encoding="utf-8") as f:
            text = f.read()
        self.assertNotIn(SECRET, text)
        self.assertNotIn("read_file", text)

    def test_out_of_order_steps(self):
        """模型回應寫在它的工具結果之後：依 step_index 歸回合；context 取 step_index 最大的那一次。"""
        self.write([user(0, T0), step(2, "GENERIC", T0 + 3), step(3, "PLANNER_RESPONSE", T0 + 4, tokens=(10, 90, 1)),
                    step(1, "PLANNER_RESPONSE", T0 + 2, tokens=(5, 0, 2), tools=1)])
        st = self.analyze()
        row = agy_sessions.turn_rows(st, False, T0)[0]
        self.assertEqual((row["calls"], row["steps"], row["tools"], row["outputTokens"], row["seconds"]), (2, 3, 1, 3, 4))
        self.assertEqual(st["ctxTokens"], 100)

    def test_running_turn(self):
        """對話摘要資料庫是 RUNNING：最後一回合執行中，耗時算到現在；IDLE 時算到最後一個步驟。"""
        self.write(TWO_TURNS)
        with mock.patch.object(agy_sessions, "conversations", return_value={C1: {"status": agy_sessions.RUNNING}}):
            rows = agy_sessions.turns_for(C1, T0 + 400)
        self.assertEqual([r["running"] for r in rows], [False, True])
        self.assertEqual(rows[-1]["seconds"], 300)
        with mock.patch.object(agy_sessions, "conversations", return_value={C1: {"status": agy_sessions.IDLE}}):
            rows = agy_sessions.turns_for(C1, T0 + 400)
        self.assertEqual((rows[-1]["running"], rows[-1]["seconds"]), (False, 30))

    def test_incremental_then_shrink(self):
        """追加的完整行才解析、寫到一半的行留到下次；檔案變短（被重寫）就從頭來。"""
        self.write(TWO_TURNS[:5], tail='{"step_index": 5, "type": "USER_IN')
        self.assertEqual(len(self.analyze()["turns"]), 1)
        with open(self.path(), "rb+") as f:
            f.truncate(len(f.read()) - len(b'{"step_index": 5, "type": "USER_IN'))
        self.write(TWO_TURNS[5:], mode="a")
        with mock.patch.object(agy_sessions, "_new_steps_state", wraps=agy_sessions._new_steps_state) as fresh:
            st = self.analyze()
        fresh.assert_not_called()  # 沒有重新解析，接著上次的位置讀
        self.assertEqual([t["calls"] for t in st["turns"]], [2, 1])
        self.write([user(0, T0 + 500), step(1, "PLANNER_RESPONSE", T0 + 501, tokens=(7, 0, 3))])
        st = self.analyze()
        self.assertEqual(len(st["turns"]), 1)
        self.assertEqual((st["turns"][0]["out"], st["ctxTokens"]), (3, 7))

    def test_old_turns_dropped_but_numbered(self):
        """快取只留最近 MAX_TURNS 回合，編號照總數算。"""
        self.write([user(0, T0), user(1, T0 + 10), user(2, T0 + 20), step(3, "PLANNER_RESPONSE", T0 + 21)])
        with mock.patch.object(agy_sessions, "MAX_TURNS", 2):
            st = self.analyze()
        rows = agy_sessions.turn_rows(st, False, T0)
        self.assertEqual([r["index"] for r in rows], [2, 3])
        self.assertEqual(rows[-1]["calls"], 1)

    def test_board_row(self):
        """總覽的 agy 列：回合數、context 只有 token 數（pct 是 None、沒有 size），執行中時本回合補上呼叫、輸出、工具。"""
        self.write(TWO_TURNS)
        row = {"tool": "agy", "turn": {"startedAt": T0 + 100, "seconds": 50}}
        agy_sessions._attach_steps(row, C1, T0 + 150)
        self.assertEqual(row["turnCount"], 2)
        self.assertEqual(row["ctx"], {"pct": None, "at": T0 + 110, "tokens": 1800})
        self.assertEqual(row["turn"], {"startedAt": T0 + 100, "seconds": 50, "calls": 1, "outputTokens": 80, "tools": 1})
        idle = {"tool": "agy"}
        agy_sessions._attach_steps(idle, C1, T0 + 150)
        self.assertNotIn("turn", idle)
        none = {"tool": "agy"}
        agy_sessions._attach_steps(none, C2, T0)  # 沒有步驟紀錄：不加任何欄位
        self.assertEqual(none, {"tool": "agy"})

    def test_transcript_path_rejects_bad_id(self):
        self.write(TWO_TURNS)
        self.assertIsNotNone(agy_sessions.transcript_path(C1))
        self.assertIsNone(agy_sessions.transcript_path("../" + C1))
        self.assertIsNone(agy_sessions.transcript_path(C2))

    def run_cli(self, *argv):
        out = io.StringIO()
        out.reconfigure = lambda **kw: None
        with mock.patch.object(sys, "argv", ["cockpit_cli.py", *argv]), mock.patch.object(sys, "stdout", out):
            cockpit_cli.main()
        return json.loads(out.getvalue())

    def test_cli_turns_for_agy(self):
        """cockpit_cli.py turns --tool agy --session <對話 id>：輸出與 Claude 相同的欄位；找不到時回錯誤訊息。"""
        self.write(TWO_TURNS)
        with mock.patch.object(agy_sessions, "conversations", return_value={}):
            out = self.run_cli("turns", "--tool", "agy", "--session", C1)
            missing = self.run_cli("turns", "--tool", "agy", "--session", C2)
        self.assertEqual(out["tool"], "agy")
        self.assertEqual([t["calls"] for t in out["turns"]], [2, 1])
        self.assertIn("tzOffset", out)
        self.assertEqual(missing["turns"], [])
        self.assertIn("找不到", missing["error"])
        self.assertNotIn(SECRET, json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
