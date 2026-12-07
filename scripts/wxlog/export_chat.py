"""把某个会话导出成可读的 Markdown 聊天记录，或一次性导出全部会话。"""
from __future__ import annotations

import argparse
import os
import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from wxlog.paths import default_path as _default  # noqa: E402

KIND_CN = {"image": "[图片]", "voice": "[语音]", "video": "[视频]",
           "sticker": "[表情包]", "location": "[位置]", "file": "[文件]",
           "link": "[链接]", "miniprogram": "[小程序]", "forward": "[转发]",
           "app": "[卡片]", "quote": "[引用]"}


def safe_name(s: str) -> str:
    s = re.sub(r'[\\/:*?"<>|\s]+', "_", s).strip("_")
    return s[:60] or "chat"


def export(con, username: str, out_dir: str) -> str:
    row = con.execute("select name, kind, member_count from chat where username=?",
                      (username,)).fetchone()
    if not row:
        return ""
    name, kind, _mc = row
    msgs = con.execute("""select ts, sender_name, is_self, kind, text, type
                          from message where chat_username=? order by ts""",
                       (username,)).fetchall()
    lines = [f"# {name}\n", f"> 会话类型：{'群聊' if kind=='group' else '私聊'}　"
                             f"消息数：{len(msgs)}　导出时间：{datetime.now():%Y-%m-%d %H:%M}\n"]
    last_day = None
    for ts, sname, is_self, k, text, t in msgs:
        dt = datetime.fromtimestamp(ts)
        day = dt.strftime("%Y-%m-%d")
        if day != last_day:
            lines.append(f"\n## {day}\n")
            last_day = day
        who = "**我**" if is_self else (f"**{sname}**" if sname else "**对方**")
        body = text or ""
        if k != "text":
            body = f"{KIND_CN.get(k, '[' + k + ']')} {body if body and not body.startswith('<') else ''}".strip()
            body = f"<sub>{body}</sub>"
        body = body.replace("\n", "  \n")
        lines.append(f"- `{dt:%H:%M}` {who}：{body}")
    path = os.path.join(out_dir, safe_name(name) + ".md")
    os.makedirs(out_dir, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=_default("work/wechat.db"))
    ap.add_argument("--out", default=_default("exports/chats"))
    ap.add_argument("--chat", default=None, help="会话名包含的关键字；配合 --all 时忽略")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--min-msgs", type=int, default=50, help="--all 时只导出消息数达标的会话")
    args = ap.parse_args()

    con = sqlite3.connect(args.db)
    if args.all:
        rows = con.execute("""select username from v_chat where msg_cnt>=?
                              order by msg_cnt desc""", (args.min_msgs,)).fetchall()
        n = 0
        for (u,) in rows:
            p = export(con, u, args.out)
            if p:
                n += 1
        print(f"[OK] 已导出 {n} 个会话到 {os.path.abspath(args.out)}")
        return 0

    if not args.chat:
        print("用法: --chat 关键字  或  --all")
        return 2
    rows = con.execute("select username,name from chat where name like ? or username like ?",
                       (f"%{args.chat}%", f"%{args.chat}%")).fetchall()
    if not rows:
        print("没找到匹配的会话")
        return 3
    for u, name in rows:
        p = export(con, u, args.out)
        print(f"[OK] {name} -> {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())