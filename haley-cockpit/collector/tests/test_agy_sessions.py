# 路徑： collector\tests\test_agy_sessions.py
# agy（Antigravity CLI）session 收集的單元測試：在暫存資料夾造假的日誌、鎖檔與對話摘要資料庫（名稱都是虛構的），
# 涵蓋執行中、閒置、停滯、剛開還沒對話、資料夾不存在、資料庫欄位缺少、鎖檔核對與排除法。
# 用法：python -X utf8 -B -m unittest discover -s collector/tests -v（在 haley-cockpit 資料夾下執行）
import atexit
import json
import os
import shutil
import sqlite3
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

from cockpit import agy_sessions, board, winproc  # noqa: E402

NOW = time.time()
STALL = 600
SCHEMA = ("CREATE TABLE conversation_summaries (conversation_id text, title text NOT NULL DEFAULT '', "
          "step_count integer NOT NULL DEFAULT 0, last_modified_time datetime NOT NULL, workspace_uris text NOT NULL, "
          "status text NOT NULL DEFAULT '', last_user_input_time datetime NOT NULL, PRIMARY KEY (conversation_id))")
C1 = "11111111-aaaa-4bbb-8ccc-000000000001"
C2 = "22222222-aaaa-4bbb-8ccc-000000000002"
C3 = "33333333-aaaa-4bbb-8ccc-000000000003"


def db_ts(t):
    """資料庫的時間格式：UTC、空白分隔、7 位小數。"""
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(t)) + ".1234567+00:00"


def filetime(epoch):
    return int(epoch * 1e7) + winproc.FILETIME_EPOCH


class Agy(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="agy-test-")
        self.agy = os.path.join(self.root, "antigravity-cli")
        os.makedirs(os.path.join(self.agy, "log"))
        os.makedirs(os.path.join(self.agy, "presence"))
        self.patch = mock.patch.object(agy_sessions, "AGY_DIR", self.agy)
        self.patch.start()
        self.locks = []
        # 程序表：explorer ← Code ← powershell ← agy（兩個終端機各一個），另有一個不在終端機裡的 agy
        self.table = {1: (0, "explorer.exe"), 2: (1, "Code.exe"), 3: (2, "powershell.exe"), 4: (2, "pwsh.exe"),
                      101: (3, "agy.exe"), 102: (4, "agy.exe"), 103: (1, "agy.exe")}
        self.created = {1: NOW - 9000, 2: NOW - 8000, 3: NOW - 7000, 4: NOW - 7000,
                        101: NOW - 3000, 102: NOW - 2000, 103: NOW - 1000}

    def tearDown(self):
        for fd in self.locks:
            os.close(fd)
        self.patch.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def procs(self):
        p = winproc.Processes.__new__(winproc.Processes)
        p.table = dict(self.table)
        p._created = {pid: filetime(t) for pid, t in self.created.items()}
        return p

    def log(self, pid, conv=None, workspace="D:\\demo\\alpha", pid_line=1, delta=0):
        """造一份日誌：檔名是程序啟動時間（本機時間），第 pid_line 行寫 pid；有對話時寫建立與接續兩行。"""
        name = time.strftime("cli-%Y%m%d_%H%M%S.log", time.localtime(self.created[pid] + delta))
        lines = ["I1212 07:00:00.000000      1 main.go:10] 開機訊息"] * (pid_line - 1)
        lines.append(f"I1212 07:00:00.000001     82 server.go:3345] Starting language server process with pid {pid}")
        lines.append(f"I1212 07:00:00.000002      1 manager.go:739] Initializing CLI store manager for workspace {workspace}")
        lines.append(f"I1212 07:00:00.000003      1 cli_setting_manager.go:105] CLI settings initialized: 設定 {C3} 內容不擷取")
        if conv:
            lines.append(f"I1212 07:00:01.000000    814 server.go:1373] Created conversation {conv} (backend=X)")
            lines.append(f"I1212 07:00:01.000001    814 conversation_manager.go:1788] Streaming conversation {conv}")
        with open(os.path.join(self.agy, "log", name), "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines) + "\n")

    def db(self, rows, schema=SCHEMA):
        con = sqlite3.connect(os.path.join(self.agy, "conversation_summaries.db"))
        con.execute(schema)
        for r in rows:
            cols = ",".join(r)
            con.execute(f"INSERT INTO conversation_summaries ({cols}) VALUES ({','.join('?' * len(r))})", list(r.values()))
        con.commit()
        con.close()

    def conv(self, cid, status, modified, title="虛構標題", user_input=None):
        return {"conversation_id": cid, "title": title, "status": f"CASCADE_RUN_STATUS_{status}",
                "last_modified_time": db_ts(modified), "workspace_uris": json.dumps(["file:///d:/demo/beta"]),
                "last_user_input_time": db_ts(user_input or modified - 60)}

    def presence(self, cid, lock=False):
        path = os.path.join(self.agy, "presence", f"{cid}.lock")
        open(path, "w").close()
        if lock:
            import msvcrt
            fd = os.open(path, os.O_RDWR)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            self.locks.append(fd)

    def collect(self):
        return {r["pid"]: r for r in agy_sessions.collect(self.procs(), NOW, STALL, detail=True)}

    def test_running_idle_stalled(self):
        """RUNNING 是執行中、IDLE 是閒置；執行中但超過停滯門檻沒更新是停滯。不在終端機裡的 agy 不列。"""
        self.log(101, C1)
        self.log(102, C2, workspace="D:\\demo\\gamma", pid_line=3)
        self.db([self.conv(C1, "RUNNING", NOW - 30, user_input=NOW - 90), self.conv(C2, "IDLE", NOW - 5000)])
        rows = self.collect()
        self.assertEqual(sorted(rows), [101, 102])
        a, b = rows[101], rows[102]
        self.assertEqual((a["tool"], a["state"], a["id"], a["title"], a["match"]), ("agy", "running", C1, "虛構標題", "log"))
        self.assertEqual((a["cwd"], a["project"]), ("D:\\demo\\alpha", "alpha"))
        self.assertAlmostEqual(a["turn"]["seconds"], 90, delta=2)
        self.assertAlmostEqual(a["lastActivity"], NOW - 30, delta=2)
        self.assertAlmostEqual(a["startedAt"], NOW - 3000, delta=1)
        self.assertEqual(a["pids"][:2], [101, 3])
        self.assertEqual(a["host"], "vscode")
        self.assertEqual((b["state"], b["project"]), ("idle", "gamma"))
        self.assertNotIn("turn", b)
        self.db_update(C1, "RUNNING", NOW - 3600)
        self.assertEqual(self.collect()[101]["state"], "stalled")

    def db_update(self, cid, status, modified):
        con = sqlite3.connect(os.path.join(self.agy, "conversation_summaries.db"))
        con.execute("UPDATE conversation_summaries SET status=?, last_modified_time=? WHERE conversation_id=?",
                    (f"CASCADE_RUN_STATUS_{status}", db_ts(modified), cid))
        con.commit()
        con.close()

    def test_new_session_without_conversation_is_idle(self):
        """日誌對到了、還沒開始對話（剛開的 agy）：閒置，工作區取自日誌。"""
        self.log(101)
        self.db([])
        row = self.collect()[101]
        self.assertEqual((row["state"], row["id"], row["project"]), ("idle", None, "alpha"))

    def test_log_must_match_pid_and_time(self):
        """日誌的 pid 不同、或檔名時間差超過 15 秒都不算；對不到時狀態未知，工作區退回空白。"""
        self.log(101, C1, delta=40)
        self.db([self.conv(C1, "RUNNING", NOW - 30)])
        self.assertEqual(self.collect()[101]["state"], "unknown")
        self.assertIsNone(agy_sessions.log_for(101, NOW - 3000))
        shutil.rmtree(os.path.join(self.agy, "log"))
        os.makedirs(os.path.join(self.agy, "log"))
        self.log(102, C1)  # 日誌是 102 的，101 不能拿去用
        self.assertIsNone(agy_sessions.log_for(101, NOW - 2000))

    def test_log_parsed_incrementally(self):
        """日誌追加接續另一個對話時，取最後一個；只認固定格式的行，設定行裡的 id 不算。"""
        self.log(101, C1)
        self.assertEqual(agy_sessions.log_for(101, NOW - 3000)["conv"], C1)
        path = os.path.join(self.agy, "log", time.strftime("cli-%Y%m%d_%H%M%S.log", time.localtime(NOW - 3000)))
        with open(path, "a", encoding="utf-8", newline="\n") as f:
            f.write(f"I1212 07:10:00.000000    900 conversation_manager.go:1788] Streaming conversation {C2}\n")
            f.write("寫到一半的行")
        self.assertEqual(agy_sessions.log_for(101, NOW - 3000)["conv"], C2)

    def test_missing_folder_skips_agy(self):
        """找不到 agy 資料夾：只略過 agy，總覽照常。"""
        shutil.rmtree(self.agy)
        self.assertEqual(agy_sessions.collect(self.procs(), NOW, STALL), [])

    def test_missing_database_or_column_skips_agy(self):
        """資料庫不存在、或欄位改名（缺 status）：只略過 agy。"""
        self.log(101, C1)
        self.assertEqual(agy_sessions.collect(self.procs(), NOW, STALL), [])
        self.db([], schema=SCHEMA.replace("status text", "run_state text"))
        self.assertEqual(agy_sessions.collect(self.procs(), NOW, STALL), [])

    def test_no_agy_process_reads_nothing(self):
        """沒有 agy 程序時不碰任何檔案（資料夾不存在也不會出錯）。"""
        self.table = {k: v for k, v in self.table.items() if v[1] != "agy.exe"}
        with mock.patch.object(agy_sessions, "conversations") as conv:
            self.assertEqual(agy_sessions.collect(self.procs(), NOW, STALL), [])
        conv.assert_not_called()

    def test_time_and_workspace_helpers(self):
        self.assertEqual(agy_sessions.db_time("2026-12-11 23:42:33.8576628+00:00"),
                         agy_sessions.db_time("2026-12-11T23:42:33.8576628Z"))
        self.assertIsNone(agy_sessions.db_time(None))
        self.assertIn("beta", agy_sessions.workspace_path('["file:///d:/demo/beta","file:///d:/x"]'))
        self.assertIsNone(agy_sessions.workspace_path("不是 JSON"))

    def test_lock_probe_without_presence_file_is_unknown(self):
        self.assertIsNone(agy_sessions.lock_held(C1))
        self.assertIsNone(agy_sessions.lock_held("../不是對話 id"))

    @unittest.skipUnless(os.name == "nt", "位元組範圍鎖的探測只在 Windows")
    def test_lock_check_and_elimination(self):
        """日誌記的對話沒被鎖住就不採用；日誌對不到的程序只剩一個、沒人認領的被鎖對話也只剩一個時，用排除法配對。"""
        self.presence(C1, lock=True)
        self.presence(C2, lock=False)
        self.presence(C3, lock=False)
        self.assertEqual([agy_sessions.lock_held(c) for c in (C1, C2, C3)], [True, False, False])
        self.log(101, C2)  # 日誌說 C2，但 C2 沒被鎖住
        self.log(102)  # 剛開、還沒對話：不參加排除法
        self.db([self.conv(C1, "IDLE", NOW - 100), self.conv(C2, "RUNNING", NOW - 10)])
        rows = self.collect()
        self.assertEqual((rows[101]["id"], rows[101]["match"], rows[101]["state"]), (C1, "lock", "idle"))
        self.assertEqual((rows[102]["id"], rows[102]["state"]), (None, "idle"))
        # 102 的日誌也不見了：對不到的程序有兩個，不猜
        os.remove(os.path.join(self.agy, "log", time.strftime("cli-%Y%m%d_%H%M%S.log", time.localtime(NOW - 2000))))
        rows = self.collect()
        self.assertEqual((rows[101]["state"], rows[101]["id"], rows[102]["state"]), ("unknown", None, "unknown"))


class BoardLabels(unittest.TestCase):
    def test_tab_titles_for_agy(self):
        """agy 的分頁名稱候選只有對話標題；沒有標題時交給排除法，不冒用 Claude Code。"""
        self.assertEqual(board.tab_titles({"tool": "agy", "title": "審查草稿"}), ["審查草稿"])
        self.assertEqual(board.tab_titles({"tool": "agy", "title": ""}), [])


if __name__ == "__main__":
    unittest.main()
