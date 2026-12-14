# 路徑： collector\tests\test_agy_usage.py
# agy（Antigravity CLI）帳號額度的單元測試：用固定的 JSON 樣本（名稱與數字都是虛構的，結構照 `agy usage --json` 的樣子）測
# 解析（已用比例＝1−remaining_fraction）、到期判斷、失敗時不寫入、背景查詢的鎖與時間戳不和 Claude 的互相阻擋、
# 快照（每一組都帶出、舊的 windows 欄位保留、重置後用量未知、太久沒成功查詢就不顯示）、組名標籤（去掉結尾的 Models）
# 與狀態列逐組顯示的 agy 段落（兩組、一組、零組、某組沒有重置時間、窄視窗）。
# 用法：python -X utf8 -B -m unittest discover -s collector/tests -v（在 haley-cockpit 資料夾下執行）
import atexit
import json
import os
import shutil
import subprocess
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
import statusline  # noqa: E402
from cockpit import agy_usage, board, common, usage, usage_fetch  # noqa: E402

NOW = 1_800_000_000.0


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def sample(now=NOW):
    """虛構的 `agy usage --json` 輸出：兩個群組；第二組沒有重置時間（和實際看到的結構一樣：沒用過的群組沒有 reset_time）。"""
    return {
        "conversation_id": "", "status": "SUCCESS", "response": "示範輸出", "duration_seconds": 0, "num_turns": 0,
        "usage": {"input_tokens": 0, "output_tokens": 0, "thinking_tokens": 0, "cache_read_tokens": 0, "total_tokens": 0},
        "command": {"name": "usage", "data": {"description": "示範", "groups": [
            {"name": "Gemini Models", "description": "示範群組", "buckets": [
                {"id": "gemini-weekly", "name": "Weekly Limit Remaining", "description": "x", "window": "weekly",
                 "remaining_fraction": 0.75, "reset_time": iso(now + 5 * 86400)},
                {"id": "gemini-5h", "name": "Five Hour Limit Remaining", "description": "x", "window": "5h",
                 "remaining_fraction": 0.5, "reset_time": iso(now + 7200)},
            ]},
            {"name": "Other Models", "description": "示範群組", "buckets": [
                {"id": "other-weekly", "name": "Weekly Limit Remaining", "window": "weekly", "remaining_fraction": 1},
                {"id": "other-5h", "name": "Five Hour Limit Remaining", "window": "5h", "remaining_fraction": 1},
            ]},
        ]}},
    }


def text_of(doc):
    return json.dumps(doc, ensure_ascii=False)


def done(stdout="", code=0):
    return subprocess.CompletedProcess(["agy", "usage", "--json"], code, stdout=stdout.encode("utf-8"), stderr=b"")


def read_cache():
    return common.read_json(usage.USAGE_PATH, None)


def cache_bytes():
    with open(usage.USAGE_PATH, "rb") as f:
        return f.read()


class Base(unittest.TestCase):
    def setUp(self):
        for p in (usage.USAGE_PATH, agy_usage.LOCK_PATH, usage_fetch.LOCK_PATH):
            if os.path.exists(p):
                os.remove(p)


class Parse(Base):
    def test_used_is_one_minus_remaining_and_windows_sorted(self):
        """已用比例＝(1−remaining_fraction)×100；每組的視窗依長短排（5 小時在前）；重置時間換成 epoch 秒。"""
        p = agy_usage.parse_usage_json(text_of(sample()))
        self.assertEqual([g["name"] for g in p["groups"]], ["Gemini Models", "Other Models"])
        first = p["groups"][0]["windows"]
        self.assertEqual([w["id"] for w in first], ["gemini-5h", "gemini-weekly"])
        self.assertEqual([w["windowMinutes"] for w in first], [300, 10080])
        self.assertEqual([w["used"] for w in first], [50.0, 25.0])
        self.assertEqual(first[0]["resetsAt"], NOW + 7200)
        self.assertEqual(first[1]["resetsAt"], NOW + 5 * 86400)
        other = p["groups"][1]["windows"]
        self.assertEqual([w["used"] for w in other], [0.0, 0.0])
        self.assertEqual([w["resetsAt"] for w in other], [None, None])

    def test_unknown_window_names(self):
        """之後出現別的視窗寫法：認得的換成分鐘數，認不得的保留原文、分鐘數是 None。"""
        self.assertEqual(agy_usage.window_minutes("5h"), 300)
        self.assertEqual(agy_usage.window_minutes("weekly"), 10080)
        self.assertEqual(agy_usage.window_minutes("2d"), 2880)
        self.assertEqual(agy_usage.window_minutes("90m"), 90)
        self.assertEqual(agy_usage.window_minutes("1.5h"), 90)
        self.assertIsNone(agy_usage.window_minutes("monthly"))
        self.assertIsNone(agy_usage.window_minutes(None))
        doc = sample()
        doc["command"]["data"]["groups"][0]["buckets"][0]["window"] = "monthly"
        w = agy_usage.parse_usage_json(text_of(doc))["groups"][0]["windows"]
        self.assertEqual([(x["window"], x["windowMinutes"]) for x in w], [("5h", 300), ("monthly", None)])

    def test_noise_around_json_is_tolerated(self):
        """前後多了雜訊行也解析得出來。"""
        p = agy_usage.parse_usage_json("some banner\n" + text_of(sample()) + "\ntrailing\n")
        self.assertEqual(len(p["groups"]), 2)

    def test_float_noise_is_clamped_but_garbage_is_rejected(self):
        """浮點誤差（略大於 1、略小於 0）夾回範圍；差很多、不是數字、布林、NaN 的視窗整個略過。"""
        doc = sample()
        buckets = doc["command"]["data"]["groups"][0]["buckets"]
        buckets[0]["remaining_fraction"] = 1.0000001
        buckets[1]["remaining_fraction"] = -0.0000001
        w = agy_usage.parse_usage_json(text_of(doc))["groups"][0]["windows"]
        self.assertEqual({x["id"]: x["used"] for x in w}, {"gemini-weekly": 0.0, "gemini-5h": 100.0})
        for bad in (2.5, -3, "0.5", True, None, float("nan")):
            doc = sample()
            doc["command"]["data"]["groups"][0]["buckets"][0]["remaining_fraction"] = bad
            w = agy_usage.parse_usage_json(json.dumps(doc))["groups"][0]["windows"]
            self.assertEqual([x["id"] for x in w], ["gemini-5h"], repr(bad))

    def test_unusable_output_returns_none(self):
        """不是 JSON、沒登入（沒有群組）、格式改了、沒有任何可用視窗：一律回傳 None。"""
        not_logged_in = {"conversation_id": "", "status": "ERROR", "response": "請先登入", "command": {"name": "usage", "data": {}}}
        empty_groups = {"command": {"data": {"groups": []}}}
        no_buckets = {"command": {"data": {"groups": [{"name": "x"}, {"name": "y", "buckets": "壞的"}, "字串", None]}}}
        all_bad = {"command": {"data": {"groups": [{"name": "x", "buckets": [{"id": "a", "remaining_fraction": "多"}, "字串"]}]}}}
        for case in ("", "   ", "不是 JSON", "[1, 2]", "null", "{}", text_of(not_logged_in), text_of(empty_groups),
                     text_of(no_buckets), text_of(all_bad), '{"command": ', text_of({"command": "字串"})):
            self.assertIsNone(agy_usage.parse_usage_json(case), repr(case)[:40])
        self.assertIsNone(agy_usage.parse_usage_json(None))

    def test_reset_time_formats(self):
        """重置時間缺少、格式不對時是 None，不讓整個視窗失效。"""
        doc = sample()
        buckets = doc["command"]["data"]["groups"][0]["buckets"]
        buckets[0]["reset_time"] = "昨天"
        buckets[1]["reset_time"] = "2026-12-12T04:18:35.123Z"
        w = {x["id"]: x for x in agy_usage.parse_usage_json(text_of(doc))["groups"][0]["windows"]}
        self.assertIsNone(w["gemini-weekly"]["resetsAt"])
        self.assertAlmostEqual(w["gemini-5h"]["resetsAt"], common.iso_to_epoch("2026-12-12T04:18:35Z") + 0.123, places=3)


class Fetch(Base):
    def _fetch(self, result=None, error=None, which="agy"):
        run = mock.Mock(side_effect=error) if error else mock.Mock(return_value=result)
        with mock.patch.object(agy_usage.shutil, "which", return_value=which), mock.patch.object(agy_usage.subprocess, "run", run):
            return agy_usage.fetch(NOW), run

    def test_success_writes_agy_field(self):
        """成功：快取的 agy 欄位有群組與查詢時間；呼叫的指令只有 `agy usage --json`。"""
        parsed, run = self._fetch(done(text_of(sample())))
        self.assertEqual(len(parsed["groups"]), 2)
        self.assertEqual(run.call_args.args[0][1:], ["usage", "--json"])
        cur = read_cache()["agy"]
        self.assertEqual(cur["seenAt"], NOW)
        self.assertEqual([g["name"] for g in cur["groups"]], ["Gemini Models", "Other Models"])
        snap = usage.snapshot(NOW + 10)["agy"]
        self.assertEqual([(w["windowMinutes"], w["used"]) for w in snap["windows"]], [(300, 50.0), (10080, 25.0)])

    def test_failures_do_not_write(self):
        """找不到 agy、逾時、無法執行、結束碼不是 0、輸出解析不了、沒登入：都回傳 None，快取原樣不動。"""
        usage.record_claude({"five_hour": {"used_percentage": 12, "resets_at": NOW + 3600}})
        usage.record_agy({"groups": [{"name": "Gemini Models", "windows": [{"id": "g", "window": "5h", "windowMinutes": 300, "used": 7.0, "resetsAt": NOW + 600}]}]}, NOW - 100)
        before = cache_bytes()
        not_logged_in = text_of({"status": "ERROR", "response": "請先登入", "command": {"name": "usage", "data": {}}})
        cases = [
            ("找不到 agy", dict(result=done(text_of(sample())), which=None)),
            ("逾時", dict(error=subprocess.TimeoutExpired("agy", 45))),
            ("無法執行", dict(error=OSError("壞了"))),
            ("結束碼不是 0", dict(result=done(text_of(sample()), code=1))),
            ("不是 JSON", dict(result=done("Error: not logged in"))),
            ("沒登入", dict(result=done(not_logged_in))),
            ("空輸出", dict(result=done(""))),
        ]
        for name, kw in cases:
            got, _ = self._fetch(**kw)
            self.assertIsNone(got, name)
            self.assertEqual(cache_bytes(), before, name)

    def test_failure_on_fresh_install_creates_nothing(self):
        """從沒成功過、也沒有快取檔時，失敗不會憑空建出快取檔。"""
        got, _ = self._fetch(error=subprocess.TimeoutExpired("agy", 45))
        self.assertIsNone(got)
        self.assertFalse(os.path.exists(usage.USAGE_PATH))
        self.assertIsNone(usage.snapshot(NOW)["agy"])

    def test_run_refresh_marks_try_releases_lock_and_waits_an_interval(self):
        """背景程序失敗時只記嘗試時間（不寫額度）、放掉鎖；一個間隔內不會再被判定為該重抓。"""
        with mock.patch.object(agy_usage.shutil, "which", return_value="agy"), \
                mock.patch.object(agy_usage.subprocess, "run", side_effect=subprocess.TimeoutExpired("agy", 45)), \
                mock.patch.object(agy_usage.common, "now", return_value=NOW):
            agy_usage.run_refresh()
        cur = read_cache()["agy"]
        self.assertEqual(cur, {"tryAt": NOW})
        self.assertFalse(os.path.exists(agy_usage.LOCK_PATH))
        self.assertFalse(agy_usage.due(NOW + 100))
        self.assertTrue(agy_usage.due(NOW + 301))

    def test_run_refresh_success_then_lock_released(self):
        with mock.patch.object(agy_usage.shutil, "which", return_value="agy"), \
                mock.patch.object(agy_usage.subprocess, "run", return_value=done(text_of(sample()))), \
                mock.patch.object(agy_usage.common, "now", return_value=NOW):
            agy_usage.run_refresh()
        cur = read_cache()["agy"]
        self.assertEqual((cur["tryAt"], cur["seenAt"]), (NOW, NOW))
        self.assertFalse(os.path.exists(agy_usage.LOCK_PATH))

    def test_run_refresh_without_agy_writes_nothing(self):
        """沒裝 agy：不搶鎖、不寫快取。"""
        with mock.patch.object(agy_usage.shutil, "which", return_value=None), \
                mock.patch.object(agy_usage.subprocess, "run") as run:
            agy_usage.run_refresh()
        self.assertEqual(run.call_count, 0)
        self.assertFalse(os.path.exists(usage.USAGE_PATH))
        self.assertFalse(os.path.exists(agy_usage.LOCK_PATH))

    def test_run_refresh_skips_when_lock_is_fresh(self):
        """另一個程序正在抓（鎖還新）就不重複執行；鎖過期則清掉重來。"""
        with open(agy_usage.LOCK_PATH, "w", encoding="utf-8") as f:
            f.write("x")
        with mock.patch.object(agy_usage.shutil, "which", return_value="agy"), \
                mock.patch.object(agy_usage.subprocess, "run", return_value=done(text_of(sample()))) as run:
            agy_usage.run_refresh()
            self.assertEqual(run.call_count, 0)
            old = time.time() - agy_usage.LOCK_STALE - 10
            os.utime(agy_usage.LOCK_PATH, (old, old))
            agy_usage.run_refresh()
            self.assertEqual(run.call_count, 1)
        self.assertFalse(os.path.exists(agy_usage.LOCK_PATH))


class Schedule(Base):
    def test_refresh_interval_and_failed_try(self):
        """快取新就不重抓；超過 5 分鐘才重抓；嘗試失敗（只有 tryAt）也要等一個間隔。"""
        now = 1_000_000.0
        self.assertTrue(agy_usage.due(now))
        common.write_json_atomic(usage.USAGE_PATH, {"agy": {"seenAt": now - 60}})
        self.assertFalse(agy_usage.due(now))
        common.write_json_atomic(usage.USAGE_PATH, {"agy": {"seenAt": now - 900, "tryAt": now - 100}})
        self.assertFalse(agy_usage.due(now))
        common.write_json_atomic(usage.USAGE_PATH, {"agy": {"seenAt": now - 900, "tryAt": now - 400}})
        self.assertTrue(agy_usage.due(now))

    def test_spawn_only_when_due_not_locked_and_agy_found(self):
        """到期才在背景啟動；鎖檔還新（另一個程序正在抓）、或找不到 agy 就不啟動。"""
        now = common.now()
        with mock.patch.object(agy_usage.subprocess, "Popen") as popen, mock.patch.object(agy_usage.shutil, "which", return_value="agy"):
            common.write_json_atomic(usage.USAGE_PATH, {"agy": {"seenAt": now - 10}})
            self.assertFalse(agy_usage.maybe_spawn(now))
            os.remove(usage.USAGE_PATH)
            self.assertTrue(agy_usage.maybe_spawn(now))
            self.assertEqual(popen.call_count, 1)
            self.assertIn("agy-usage-refresh", popen.call_args.args[0])
            with open(agy_usage.LOCK_PATH, "w", encoding="utf-8") as f:
                f.write("x")
            self.assertFalse(agy_usage.maybe_spawn(now))
            self.assertEqual(popen.call_count, 1)
        with mock.patch.object(agy_usage.subprocess, "Popen") as popen, mock.patch.object(agy_usage.shutil, "which", return_value=None):
            os.remove(agy_usage.LOCK_PATH)
            self.assertFalse(agy_usage.maybe_spawn(now))
            self.assertEqual(popen.call_count, 0)

    def test_claude_and_agy_do_not_block_each_other(self):
        """各用自己的鎖與時間戳：Claude 剛查過、Claude 的鎖還新，都不影響 agy；反過來也一樣。"""
        now = common.now()
        self.assertNotEqual(os.path.abspath(agy_usage.LOCK_PATH), os.path.abspath(usage_fetch.LOCK_PATH))
        with mock.patch.object(agy_usage.subprocess, "Popen") as popen, mock.patch.object(agy_usage.shutil, "which", return_value="agy"):
            # Claude 剛查過（時間戳新）、Claude 的鎖還新：agy 照常啟動
            common.write_json_atomic(usage.USAGE_PATH, {"claudeUsage": {"seenAt": now - 5, "tryAt": now - 5}})
            with open(usage_fetch.LOCK_PATH, "w", encoding="utf-8") as f:
                f.write("x")
            self.assertTrue(agy_usage.maybe_spawn(now))
            os.remove(usage_fetch.LOCK_PATH)
            # agy 剛查過、agy 的鎖還新：Claude 照常啟動
            common.write_json_atomic(usage.USAGE_PATH, {"agy": {"seenAt": now - 5, "tryAt": now - 5}})
            with open(agy_usage.LOCK_PATH, "w", encoding="utf-8") as f:
                f.write("x")
            self.assertFalse(agy_usage.maybe_spawn(now))
            self.assertTrue(usage_fetch.maybe_spawn(now))
            self.assertEqual(popen.call_count, 2)

    def test_agy_record_keeps_claude_usage_and_vice_versa(self):
        """寫 agy 欄位不動 Claude 的快取；Claude 的寫入也不動 agy 欄位。"""
        usage.record_usage_text({"five_hour": {"used": 11.0, "resetsAt": NOW + 3600}, "seven_day": None,
                                 "models": {"Fable": {"used": 36.0, "resetsAt": NOW + 86400}}}, NOW)
        usage.record_agy(agy_usage.parse_usage_json(text_of(sample())), NOW)
        store = read_cache()
        self.assertEqual(store["claudeUsage"]["models"]["Fable"]["used"], 36.0)
        self.assertEqual(store["claude"]["five_hour"]["used"], 11.0)
        usage.mark_usage_try(NOW + 1)
        usage.record_usage_text({"five_hour": None, "seven_day": None, "models": {}}, NOW + 2)
        self.assertEqual(len(read_cache()["agy"]["groups"]), 2)
        usage.mark_agy_try(NOW + 3)
        store = read_cache()
        self.assertEqual((store["agy"]["tryAt"], store["agy"]["seenAt"]), (NOW + 3, NOW))
        self.assertEqual(store["claudeUsage"]["tryAt"], NOW + 1)


class Snapshot(Base):
    def _record(self, doc=None, at=NOW):
        usage.record_agy(agy_usage.parse_usage_json(text_of(doc or sample(at))), at)

    def test_primary_group_is_gemini_and_all_groups_kept(self):
        """windows 欄位為舊的讀取端保留：仍是 Gemini 那一組（沒有 Gemini 群組時是第一組）；全部群組依 agy 給的順序帶在 groups 裡。"""
        self._record()
        snap = usage.snapshot(NOW + 60)["agy"]
        self.assertEqual([w["id"] for w in snap["windows"]], ["gemini-5h", "gemini-weekly"])
        self.assertEqual([g["name"] for g in snap["groups"]], ["Gemini Models", "Other Models"])
        self.assertEqual(snap["seenAt"], NOW)
        doc = sample()
        doc["command"]["data"]["groups"].reverse()
        self._record(doc)
        snap = usage.snapshot(NOW + 60)["agy"]
        self.assertEqual(snap["windows"][0]["id"], "gemini-5h", "群組順序變了也選 Gemini")
        self.assertEqual([g["name"] for g in snap["groups"]], ["Other Models", "Gemini Models"], "groups 保持 agy 給的順序")
        doc["command"]["data"]["groups"][1]["name"] = "Example Models"
        self._record(doc)
        self.assertEqual(usage.snapshot(NOW + 60)["agy"]["windows"][0]["id"], "other-5h", "沒有 Gemini 群組取第一組")

    def test_expired_window_is_unknown_and_window_without_reset_stays(self):
        """重置時間已過的視窗用量未知（None）；沒有重置時間的視窗照常顯示用量。"""
        doc = sample()
        doc["command"]["data"]["groups"][0]["buckets"][1]["reset_time"] = iso(NOW + 600)  # 5 小時視窗十分鐘後重置
        self._record(doc)
        self.assertEqual(usage.snapshot(NOW + 500)["agy"]["windows"][0]["used"], 50.0)
        snap = usage.snapshot(NOW + 700)["agy"]  # 重置後、但離上次成功查詢還沒超過 AGY_STALE
        used = {w["id"]: w["used"] for w in snap["windows"]}
        self.assertEqual(used, {"gemini-5h": None, "gemini-weekly": 25.0})
        other = {w["id"]: w["used"] for w in snap["groups"][1]["windows"]}
        self.assertEqual(other, {"other-5h": 0.0, "other-weekly": 0.0})

    def test_hidden_when_stale_or_missing(self):
        """沒查過、最近一次成功查詢太久以前（之後一直失敗：沒登入、agy 不見了）、欄位壞掉：不顯示，也不影響其他用量。"""
        usage.record_claude({"five_hour": {"used_percentage": 12, "resets_at": NOW + 3600}})
        self.assertIsNone(usage.snapshot(NOW)["agy"])
        self._record()
        self.assertIsNotNone(usage.snapshot(NOW + usage.AGY_STALE)["agy"])
        later = usage.snapshot(NOW + usage.AGY_STALE + 1)
        self.assertIsNone(later["agy"])
        self.assertIsNotNone(later["claude"].get("five_hour"))
        for bad in (None, [], "壞的", {"seenAt": NOW}, {"seenAt": NOW, "groups": []}, {"seenAt": NOW, "groups": [{"name": "x", "windows": []}]}):
            common.write_json_atomic(usage.USAGE_PATH, {"agy": bad})
            self.assertIsNone(usage.snapshot(NOW)["agy"], repr(bad))

    def test_failed_try_after_success_keeps_numbers_until_stale(self):
        """成功之後的失敗只記嘗試時間：舊數字照樣顯示，直到超過 AGY_STALE。"""
        self._record()
        usage.mark_agy_try(NOW + 400)
        self.assertEqual(usage.snapshot(NOW + 400)["agy"]["windows"][0]["used"], 50.0)
        self.assertIsNone(usage.snapshot(NOW + usage.AGY_STALE + 1)["agy"])


class Groups(Base):
    def test_label_drops_trailing_models(self):
        """組名去掉結尾的「 Models」「 models」；沒有這個結尾、去完會變空、沒有名稱時照原樣。"""
        for name, want in (("Gemini Models", "Gemini"), ("Claude and GPT models", "Claude and GPT"), ("Gemini", "Gemini"),
                           ("Models", "Models"), (" Models", "Models"), ("Gemini Modelsx", "Gemini Modelsx"),
                           ("Gemini  Models", "Gemini"), ("Models Models", "Models"), ("", ""), (None, "")):
            self.assertEqual(usage.agy_group_label(name), want, repr(name))

    def test_groups_for_display_keep_order_and_skip_unusable(self):
        """逐組顯示的清單：依 groups 的順序、帶標籤；沒有視窗或壞掉的群組略過。"""
        snap = {"seenAt": NOW, "windows": [], "groups": [
            {"name": "Gemini Models", "windows": [{"id": "a"}]}, {"name": "Claude and GPT models", "windows": [{"id": "b"}]},
            {"name": "空的", "windows": []}, "壞的", {"name": "壞視窗", "windows": "壞的"}, None]}
        got = [(label, [w["id"] for w in windows]) for label, windows in usage.agy_groups(snap)]
        self.assertEqual(got, [("Gemini", ["a"]), ("Claude and GPT", ["b"])])

    def test_groups_for_display_fall_back_to_windows_and_handle_nothing(self):
        """沒有 groups 的舊資料退回 windows、當作一組沒有名稱的群組；沒有任何可顯示的就是空清單。"""
        old = {"seenAt": NOW, "windows": [{"id": "a"}]}
        self.assertEqual([(label, [w["id"] for w in ws]) for label, ws in usage.agy_groups(old)], [("", ["a"])])
        self.assertEqual(len(usage.agy_groups({**old, "groups": []})), 1)
        for nothing in (None, {}, [], "壞的", {"seenAt": NOW, "windows": [], "groups": []}, {"groups": [{"name": "x", "windows": []}]}):
            self.assertEqual(usage.agy_groups(nothing), [], repr(nothing))


class BoardAndCli(Base):
    def test_board_collect_triggers_both_background_refreshes_only_when_asked(self):
        """總覽要求刷新用量時，Claude 與 agy 的背景查詢各觸發一次；沒要求時都不觸發；快照帶出 agy 額度。"""
        self._record_now()
        patches = [mock.patch.object(board.claude_sessions, "collect", return_value=[]),
                   mock.patch.object(board.codex_sessions, "collect", return_value=([], [])),
                   mock.patch.object(board.agy_sessions, "collect", return_value=[]),
                   mock.patch.object(board.codex_sessions, "newest_rate", return_value=None),
                   mock.patch.object(board, "Processes", return_value=object())]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        with mock.patch.object(board.usage_fetch, "maybe_spawn") as claude_spawn, mock.patch.object(board.agy_usage, "maybe_spawn") as agy_spawn:
            out = board.collect(refresh_usage=True)
            self.assertEqual((claude_spawn.call_count, agy_spawn.call_count), (1, 1))
            self.assertEqual([w["id"] for w in out["usage"]["agy"]["windows"]], ["gemini-5h", "gemini-weekly"])
            board.collect(refresh_usage=False)
            self.assertEqual((claude_spawn.call_count, agy_spawn.call_count), (1, 1))

    def _record_now(self):
        now = common.now()
        usage.record_agy(agy_usage.parse_usage_json(text_of(sample(now))), now)

    def test_cli_subcommand_runs_agy_refresh(self):
        """cockpit_cli.py agy-usage-refresh 進入 agy 的背景程序，不碰 Claude 的。"""
        with mock.patch.object(sys, "argv", ["cockpit_cli.py", "agy-usage-refresh"]), \
                mock.patch.object(cockpit_cli.agy_usage, "run_refresh") as agy_run, \
                mock.patch.object(cockpit_cli.usage_fetch, "run_refresh") as claude_run:
            cockpit_cli.main()
        self.assertEqual((agy_run.call_count, claude_run.call_count), (1, 0))


class StatusLine(Base):
    def _sample(self, now=NOW):
        """sample() 的 Other 群組用量是 0（狀態列會隱藏）；這裡把它改成 0.4%（畫面寫 0%、照樣顯示），讓逐組顯示的測試仍有兩組。"""
        doc = sample(now)
        for bucket in doc["command"]["data"]["groups"][1]["buckets"]:
            bucket["remaining_fraction"] = 0.996
        return doc

    def _snap(self, now=NOW, doc=None):
        usage.record_agy(agy_usage.parse_usage_json(text_of(doc or self._sample(now))), now)
        snap = usage.snapshot(now + 1)
        snap["claude"] = {"five_hour": {"used": 11.0, "resetsAt": now + 7000}, "seven_day": {"used": 45.0, "resetsAt": now + 400000},
                          "models": [{"label": "Fable", "used": 36.0, "resetsAt": now + 400000}]}
        snap["codex"] = {"primary": {"used": 35.0, "resetsAt": now + 500000, "windowMinutes": 10080}, "secondary": None}
        return snap

    def _plain(self, snap, cols, now=NOW):
        return statusline._ANSI.sub("", statusline.line_usage(snap, now, cols))

    def test_agy_segment_format(self):
        """每一組各一段、依 groups 的順序：agy <組名> <視窗> <進度條> <比例>%；組名去掉結尾的 Models；5 小時在前、7 天在後。"""
        plain = self._plain(self._snap(), 300)
        self.assertRegex(plain, r"agy Gemini 5h \S+ 50% 2時00分後重置  7d \S+ 25% 5天0時後重置 │ agy Other 5h \S+ 0%  7d \S+ 0%$")
        self.assertLess(plain.index("Codex"), plain.index("agy Gemini"))
        self.assertLess(plain.index("agy Gemini"), plain.index("agy Other"))

    def test_groups_follow_agys_order_and_names_are_shortened(self):
        """群組順序換了，畫面跟著換；「 Models」「 models」結尾都去掉，沒有這個結尾的名稱照原樣。"""
        snap = self._snap()
        first, second = snap["agy"]["groups"]
        snap["agy"] = {**snap["agy"], "groups": [{**second, "name": "Claude and GPT models"}, {**first, "name": "Plain"}]}
        plain = self._plain(snap, 300)
        self.assertRegex(plain, r"agy Claude and GPT 5h \S+ 0%  7d \S+ 0% │ agy Plain 5h \S+ 50% 2時00分後重置  7d \S+ 25% 5天0時後重置$")
        self.assertNotIn("Models", plain)
        self.assertNotIn("models", plain)

    def test_single_group_differs_only_by_the_group_name(self):
        """只有一組：除了多一個組名，和以前相同；150 欄放得下（以前就放得下）。"""
        snap = self._snap()
        first = snap["agy"]["groups"][0]
        snap["agy"] = {"seenAt": snap["agy"]["seenAt"], "windows": first["windows"], "groups": [first]}
        plain = self._plain(snap, 300)
        self.assertEqual(plain.count("agy "), 1)
        self.assertNotIn("Other", plain)
        self.assertRegex(plain.replace("agy Gemini ", "agy "), r"agy 5h \S+ 50% 2時00分後重置  7d \S+ 25% 5天0時後重置$")
        self.assertLessEqual(statusline.visible_width(statusline.line_usage(snap, NOW, 150)), 150)

    def test_window_without_reset_time_shows_ratio_only(self):
        """沒有重置時間的視窗（沒用過的群組，或群組裡的某一個視窗）：照樣畫比例，不寫重置倒數、也不寫已重置，不報錯。"""
        doc = self._sample()
        del doc["command"]["data"]["groups"][0]["buckets"][0]["reset_time"]  # Gemini 的每週視窗
        plain = self._plain(self._snap(doc=doc), 300)
        gemini = plain.split("agy Gemini ")[1].split(" │ ")[0]
        self.assertRegex(gemini, r"^5h \S+ 50% 2時00分後重置  7d \S+ 25%$")
        self.assertRegex(plain.split("agy Other ")[1], r"^5h \S+ 0%  7d \S+ 0%$")
        self.assertNotIn("已重置", plain)

    def test_fits_widths_and_shrinks_like_other_usage(self):
        """窄時依現有規則縮短（先去倒數、再縮進度條）：放得下的寬度不會超出，越窄越短；每一組都還在。
        兩組都顯示之後最窄的版本比以前寬（見下一個測試），所以這裡的最小寬度取最窄版本的實測寬度。"""
        snap = self._snap()
        narrowest = statusline.visible_width(statusline._usage_variant(snap, NOW + 1, 4, False))
        widths = []
        for cols in (300, 260, 220, 180, narrowest):
            text = statusline.line_usage(snap, NOW + 1, cols)
            self.assertLessEqual(statusline.visible_width(text), cols, cols)
            self.assertIn("agy Gemini 5h", text)
            self.assertIn("agy Other 5h", text)
            widths.append(statusline.visible_width(text))
        self.assertEqual(widths, sorted(widths, reverse=True))
        self.assertLess(widths[-1], widths[0])

    def test_narrow_window_keeps_every_group_and_drops_agy_countdowns(self):
        """88 欄：全部縮完（進度條 4 格、次要視窗不寫倒數）仍放不下，維持最窄的版本、每一組都在、不報錯，和以前放不下時的做法一樣。"""
        snap = self._snap()
        text = statusline.line_usage(snap, NOW + 1, 88)
        self.assertEqual(text, statusline._usage_variant(snap, NOW + 1, 4, False))
        plain = statusline._ANSI.sub("", text)
        agy = plain[plain.index("agy Gemini"):]
        self.assertIn("agy Other 5h", agy)
        self.assertNotIn("後重置", agy)

    def test_no_group_means_no_segment(self):
        """沒有任何可顯示的群組（沒有、空的、壞的）：整段不出現，其餘用量照舊。"""
        snap = self._snap()
        for empty in (None, {}, {"seenAt": NOW, "windows": [], "groups": []}, {"seenAt": NOW, "groups": [{"name": "x", "windows": []}]}):
            snap["agy"] = empty
            plain = self._plain(snap, 300)
            self.assertNotIn("agy", plain, repr(empty))
            self.assertIn("Fable 7d", plain)
            self.assertIn("Codex 7d", plain)

    def test_no_agy_means_no_segment(self):
        """沒有 agy 額度（沒裝、沒登入、太久沒查到）時整段不出現，其餘用量照舊。"""
        snap = self._snap()
        snap["agy"] = None
        plain = statusline._ANSI.sub("", statusline.line_usage(snap, NOW + 1, 220))
        self.assertNotIn("agy", plain)
        self.assertIn("Fable 7d", plain)
        del snap["agy"]
        self.assertNotIn("agy", statusline.line_usage(snap, NOW + 1, 220))

    def test_expired_and_unknown_windows(self):
        """重置後的視窗顯示「已重置」；認不得的視窗寫法照 agy 的原文當標籤。"""
        doc = self._sample()
        buckets = doc["command"]["data"]["groups"][0]["buckets"]
        buckets[0]["window"] = "monthly"
        buckets[1]["reset_time"] = iso(NOW + 600)
        usage.record_agy(agy_usage.parse_usage_json(text_of(doc)), NOW)
        snap = usage.snapshot(NOW + 700)
        plain = statusline._ANSI.sub("", statusline.line_usage(snap, NOW + 700, 220))
        self.assertIn("agy Gemini 5h 已重置", plain)
        self.assertRegex(plain, r"monthly \S+ 25%")
        self.assertRegex(plain, r"agy Other 5h \S+ 0%  7d \S+ 0%$", "其他群組不受影響")

    def test_zero_window_is_hidden_within_a_group(self):
        """一組裡用量是 0 的視窗不畫，同組其他視窗與組名照舊；0.4%（畫面寫 0%）不算 0，照樣顯示。"""
        doc = self._sample()
        gemini = doc["command"]["data"]["groups"][0]["buckets"]
        gemini[0]["remaining_fraction"] = 1  # 每週視窗用量 0
        plain = self._plain(self._snap(doc=doc), 300)
        segment = plain.split("agy Gemini ")[1].split(" │ ")[0]
        self.assertRegex(segment, r"^5h \S+ 50% 2時00分後重置$")
        self.assertNotIn("7d", segment)
        self.assertRegex(plain, r"agy Other 5h \S+ 0%  7d \S+ 0%$", "0.4% 照樣顯示")

    def test_group_with_all_windows_zero_loses_its_name(self):
        """一組的視窗全部是 0：連組名一起拿掉，其他組與其他用量照舊。"""
        plain = self._plain(self._snap(doc=sample()), 300)  # sample() 的 Other 群組兩個視窗都是 0
        self.assertNotIn("Other", plain)
        self.assertEqual(plain.count("agy "), 1)
        self.assertRegex(plain, r"agy Gemini 5h \S+ 50% 2時00分後重置  7d \S+ 25% 5天0時後重置$")
        self.assertIn("Fable 7d", plain)

    def test_all_groups_zero_means_no_agy_segment(self):
        """每一組都全是 0：agy 段落整段不出現，其餘用量照舊。"""
        doc = sample()
        for bucket in doc["command"]["data"]["groups"][0]["buckets"]:
            bucket["remaining_fraction"] = 1
        plain = self._plain(self._snap(doc=doc), 300)
        self.assertNotIn("agy", plain)
        self.assertIn("Fable 7d", plain)
        self.assertIn("Codex 7d", plain)

    def test_hidden_zero_does_not_change_cached_data(self):
        """只改顯示層：用量快取裡 0 的視窗仍在（Other 群組的兩個視窗 used 是 0.0），不因為不顯示就被丟掉。"""
        self._snap(doc=sample())
        other = {w["id"]: w["used"] for g in usage.snapshot(NOW + 1)["agy"]["groups"] if g["name"] == "Other Models" for w in g["windows"]}
        self.assertEqual(other, {"other-5h": 0.0, "other-weekly": 0.0})


if __name__ == "__main__":
    unittest.main()
