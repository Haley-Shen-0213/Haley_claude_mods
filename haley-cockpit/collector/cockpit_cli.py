# 路徑： collector\cockpit_cli.py
# 駕駛艙資料的命令列出口，給 haley-cockpit mod 呼叫：board／edits／turns／reads／agents 等查詢，結果以一行 JSON 印到 stdout。
# mod 在自己的環境裡不能讀超過 4 MiB 的檔案，session 紀錄檔動輒十幾 MB，所以解析交給這支程式。
import argparse
import json
import os
import sys

from cockpit import agy_sessions, agy_usage, board, claude_sessions, codex_sessions, common, skills, updater, usage, usage_fetch, workflows
from cockpit.winproc import Processes


def _session_paths(ids, all_live):
    out = []
    if all_live:
        procs = Processes()
        for s in claude_sessions.registered():
            if claude_sessions.is_alive(s, procs):
                path = claude_sessions.transcript_path(s)
                if path:
                    out.append((s["sessionId"], s.get("cwd"), path, s.get("status") == "busy"))
        return out
    for sid in ids or []:
        s = claude_sessions.find(sid)
        if not s:
            continue
        path = s.get("_path") or claude_sessions.transcript_path(s)
        if path:
            out.append((sid, s.get("cwd"), path, s.get("status") == "busy"))
    return out


def cmd_edits(args):
    merged = {}
    for sid, cwd, path, _ in _session_paths(args.session, args.all):
        st = claude_sessions.analyze(path, sid)
        for row in claude_sessions.edit_rows(st):
            hit = merged.setdefault(row["path"], {"path": row["path"], "count": 0, "lastAt": None, "sessions": 0})
            hit["count"] += row["count"]
            hit["sessions"] += 1
            if row["lastAt"] and (hit["lastAt"] is None or row["lastAt"] > hit["lastAt"]):
                hit["lastAt"] = row["lastAt"]
    rows = sorted(merged.values(), key=lambda r: (-r["count"], -(r["lastAt"] or 0)))
    return {"now": common.now(), "tzOffset": board.tz_offset(), "files": rows, "total": sum(r["count"] for r in rows)}


def cmd_turns(args):
    if args.tool != "claude":
        # --session 給總覽那一列的 id（agy 的對話 id、Codex 的 thread id）；輸出欄位與 Claude 相同，agy 另多 steps
        now_ts = common.now()
        source = agy_sessions if args.tool == "agy" else codex_sessions
        rows = source.turns_for(args.session[0], now_ts)
        out = {"now": now_ts, "tzOffset": board.tz_offset(), "tool": args.tool, "turns": rows or []}
        if rows is None:
            out["error"] = "找不到這個 agy 對話的步驟紀錄" if args.tool == "agy" else "找不到這個 Codex session 的紀錄檔"
        return out
    found = _session_paths(args.session, False)
    if not found:
        return {"now": common.now(), "turns": [], "error": "找不到這個 session 的紀錄檔"}
    sid, _, path, busy = found[0]
    st = claude_sessions.analyze(path, sid)
    return {"now": common.now(), "tzOffset": board.tz_offset(), "turns": claude_sessions.turn_rows(st, busy, common.now())}


def cmd_reads(args):
    """這個 session（含子代理）讀了哪些檔：開場自動載入、Read 工具、Bash／PowerShell 推測、搜尋次數。"""
    found = _session_paths(args.session, False)
    base = {"now": common.now(), "tzOffset": board.tz_offset()}
    if not found:
        return {**base, "loaded": [], "files": [], "total": 0, "shell": [], "searches": {}, "agents": 0, "error": "找不到這個 session 的紀錄檔"}
    sid, _, path, _ = found[0]
    main = claude_sessions.analyze(path, sid)
    subs = [claude_sessions.analyze(p, f"{sid}-{os.path.basename(p)[:-6]}", sub=True) for p in claude_sessions.subagent_transcripts(path)]
    return {**base, **claude_sessions.read_view(main, subs)}


def cmd_agents(args):
    """這個 session 的工作流程（Workflow 工具）與它們派出的代理：官方的子代理清單不含這些。"""
    found = _session_paths(args.session, False)
    if not found:
        return {"now": common.now(), "tzOffset": board.tz_offset(), "runs": [], "error": "找不到這個 session 的紀錄檔"}
    stall_s = common.stall_minutes(args.stall_minutes) * 60
    now_ts = common.now()
    return {"now": now_ts, "tzOffset": board.tz_offset(), "runs": workflows.collect_session(found[0][2], now_ts, stall_s)}


def main():
    ap = argparse.ArgumentParser(description="haley-cockpit 資料收集")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("agents", help="工作流程與它們派出的代理")
    a.add_argument("--session", action="append", required=True)
    a.add_argument("--stall-minutes")
    b = sub.add_parser("board", help="所有 session 總覽與帳號用量")
    b.add_argument("--stall-minutes")
    b.add_argument("--claude-rate", help="mod 從 $.session.usage() 取得的 Claude 用量（狀態列 stdin 的 rate_limits 格式）")
    b.add_argument("--claude-session", help="--claude-rate 來自哪個 session；用來判斷是不是剛收到的新回應")
    e = sub.add_parser("edits", help="編輯熱點")
    e.add_argument("--session", action="append")
    e.add_argument("--all", action="store_true", help="所有存活的 Claude session")
    r = sub.add_parser("reads", help="讀取紀錄")
    r.add_argument("--session", action="append", required=True)
    t = sub.add_parser("turns", help="回合時間軸")
    t.add_argument("--session", action="append", required=True, help="Claude 的 session id；--tool agy 時是 agy 的對話 id，--tool codex 時是 Codex 的 thread id")
    t.add_argument("--tool", choices=("claude", "agy", "codex"), default="claude", help="哪一種 session（預設 claude）")
    sub.add_parser("usage-refresh", help="背景重抓各模型的額度（執行官方 /usage 並解析；一般由總覽自動觸發）")
    sub.add_parser("agy-usage-refresh", help="背景重抓 agy 的額度（執行官方 agy usage --json 並解析；一般由總覽自動觸發）")
    su = sub.add_parser("startup", help="mod 載入時：改寫狀態列啟動程式；市集安裝且加 --check 時查新版")
    su.add_argument("--root", required=True, help="目前載入的外掛根目錄（$.plugin.root）")
    su.add_argument("--check", action="store_true")
    sk = sub.add_parser("skills", help="技能清單：使用者層與入口資料夾層的 SKILL.md 名稱與描述")
    sk.add_argument("--root", required=True, help="入口資料夾（$.session.root()）")
    sk.add_argument("--codex", action="store_true", help="也列 Codex 的 ~/.agents/skills（選配）")
    sk.add_argument("--agy", action="store_true", help="也列 agy 的 ~/.gemini/config/skills（選配）")
    ve = sub.add_parser("version", help="版本查詢：目前版本、安裝方式、上次查到的市集最新版；加 --check 馬上向市集查")
    ve.add_argument("--root", required=True, help="目前載入的外掛根目錄（$.plugin.root）")
    ve.add_argument("--check", action="store_true")
    sub.add_parser("update-asked", help="記下已詢問過使用者要不要開啟自動更新")
    ua = sub.add_parser("update-apply", help="執行官方 claude plugin update")
    ua.add_argument("--marketplace", required=True)
    args = ap.parse_args()
    if args.cmd == "usage-refresh":
        usage_fetch.run_refresh()
        return
    if args.cmd == "agy-usage-refresh":
        agy_usage.run_refresh()
        return
    if args.cmd == "startup":
        result = updater.startup(args.root, args.check)
    elif args.cmd == "skills":
        result = skills.collect(args.root, include_codex=args.codex, include_agy=args.agy)
    elif args.cmd == "version":
        result = updater.version_info(args.root, check_now=args.check)
    elif args.cmd == "update-asked":
        result = updater.mark_asked()
    elif args.cmd == "update-apply":
        result = updater.apply(args.marketplace)
    elif args.cmd == "board":
        if args.claude_rate:
            try:
                usage.record_claude(json.loads(args.claude_rate),
                                    f"mod:{args.claude_session}" if args.claude_session else None)
            except ValueError:
                pass
        result = board.collect(detail=True, stall_override=args.stall_minutes, with_sparks=True, refresh_usage=True)
    elif args.cmd == "edits":
        result = cmd_edits(args)
    elif args.cmd == "agents":
        result = cmd_agents(args)
    elif args.cmd == "reads":
        result = cmd_reads(args)
    else:
        result = cmd_turns(args)
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(json.dumps(result, ensure_ascii=False))
    sys.stdout.flush()


if __name__ == "__main__":
    main()
