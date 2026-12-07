"""把解密后的微信数据库整理成一个干净的分析库 work/wechat.db。

输入: work/decrypted/{message_*, contact, ...}
输出: work/wechat.db  (chat / person / message 三张表 + 若干视图)
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import sqlite3
import sys
import time
from datetime import datetime, timezone, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from wxlog.paths import default_path, pick_account  # noqa: E402

try:
    import zstandard as zstd
    _DC = zstd.ZstdDecompressor()
except Exception:  # pragma: no cover
    _DC = None

CST = timezone(timedelta(hours=8))
TYPE_NAME = {
    1: "text", 3: "image", 34: "voice", 42: "contact", 43: "video",
    47: "sticker", 48: "location", 49: "app", 50: "voip", 10000: "system",
    10002: "system", 49 | (1 << 32): "app_text", 49 | (6 << 32): "app_file",
    49 | (5 << 32): "app_link", 49 | (57 << 32): "app_quote",
    49 | (2000 << 32): "app_miniprogram", 49 | (2001 << 32): "app_miniprogram",
    49 | (19 << 32): "app_forward", 49 | (63 << 32): "app_live",
}
TITLE_RE = re.compile(r"<title>(.*?)</title>", re.S)
TYPE_TXT_RE = re.compile(r"<type>(\d+)</type>", re.S)


def zstd_maybe(val, ct):
    if val is None:
        return ""
    if isinstance(val, str):
        return val
    if ct == 4 and _DC is not None:
        try:
            return _DC.decompress(val).decode("utf-8", "replace")
        except Exception:
            pass
    try:
        return val.decode("utf-8", "replace")
    except Exception:
        return ""


def split_group_prefix(text: str, sender: str) -> str:
    """群聊文本以 'wxid_xxx:\\n' 开头，去掉它。"""
    if text.startswith(sender + ":\n"):
        return text[len(sender) + 2:]
    m = re.match(r"^[a-zA-Z0-9_\-@.]{5,64}:\n", text)
    if m:
        return text[m.end():]
    return text


def classify(local_type: int) -> tuple[int, int, str]:
    t = local_type & 0xFFFFFFFF
    st = local_type >> 32
    return t, st, TYPE_NAME.get(local_type, TYPE_NAME.get(t, f"type_{local_type}"))


def extract_text(t: int, st: int, raw: str, sender: str, is_group: bool) -> tuple[str, str]:
    if t == 1:
        txt = split_group_prefix(raw, sender) if is_group else raw
        return "text", txt.strip("\x00")
    if t == 3:
        return "image", "<图片>"
    if t == 34:
        return "voice", "<语音>"
    if t == 43:
        return "video", "<视频>"
    if t == 47:
        return "sticker", "<表情包>"
    if t == 48:
        return "location", "<位置>"
    if t == 49:
        body = split_group_prefix(raw, sender) if is_group else raw
        m = TITLE_RE.search(body)
        title = (m.group(1).strip() if m else "")
        kind = "app"
        if st == 57:
            kind = "quote"
        elif st == 6:
            kind = "file"
        elif st in (5, 4):
            kind = "link"
        elif st in (2000, 2001, 2002):
            kind = "miniprogram"
        elif st == 19:
            kind = "forward"
        return kind, title or f"<{kind}>"
    if t in (10000, 10002):
        return "system", split_group_prefix(raw, sender) if is_group else raw
    return "other", f"<{t}>"


def build(decrypted_root: str, out_path: str, my_wxid: str) -> None:
    t0 = time.time()
    if os.path.exists(out_path):
        os.remove(out_path)
    dst = sqlite3.connect(out_path)
    dst.executescript("""
        PRAGMA journal_mode=WAL;
        PRAGMA synchronous=OFF;
        CREATE TABLE person(
            username TEXT PRIMARY KEY, name TEXT, alias TEXT, remark TEXT, nick TEXT);
        CREATE TABLE chat(
            username TEXT PRIMARY KEY, name TEXT, kind TEXT, member_count INTEGER,
            is_pinned INTEGER DEFAULT 0, last_ts INTEGER);
        CREATE TABLE message(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_username TEXT NOT NULL,
            chat_name TEXT,
            src_db TEXT,
            src_table TEXT,
            local_id INTEGER,
            server_id INTEGER,
            sender TEXT,
            sender_name TEXT,
            is_self INTEGER,
            type INTEGER,
            subtype INTEGER,
            kind TEXT,
            ts INTEGER,
            day TEXT,
            hour INTEGER,
            weekday INTEGER,
            text TEXT,
            UNIQUE(src_db, src_table, local_id));
        CREATE INDEX idx_msg_chat ON message(chat_username, ts);
        CREATE INDEX idx_msg_ts ON message(ts);
        CREATE INDEX idx_msg_self ON message(is_self, kind);
    """)

    # ---------- 联系人 ----------
    cpath = os.path.join(decrypted_root, "contact", "contact.db")
    persons = {}
    if os.path.exists(cpath):
        ccon = sqlite3.connect(cpath)
        for u, alias, remark, nick in ccon.execute(
                "select username, alias, remark, nick_name from contact"):
            disp = remark or nick or alias or u
            persons[u] = (disp, alias or "", remark or "", nick or "")
        ccon.close()
    dst.executemany("insert into person(username,name,alias,remark,nick) values(?,?,?,?,?)",
                    [(u, v[0], v[1], v[2], v[3]) for u, v in persons.items()])

    # ---------- 会话元信息 ----------
    spath = os.path.join(decrypted_root, "session", "session.db")
    sessions = {}
    if os.path.exists(spath):
        scon = sqlite3.connect(spath)
        try:
            for u, t, last in scon.execute("select username, type, last_timestamp from SessionTable"):
                sessions[u] = (t, last)
        except sqlite3.Error:
            pass
        scon.close()

    def kind_of(u: str) -> str:
        if u.endswith("@chatroom"):
            return "group"
        if u.startswith("gh_") or u == "brandsessionholder":
            return "official"
        if u in ("filehelper", "notifymessage", "medianote", "floatbottle"):
            return "system"
        if u.endswith("@openim"):
            return "openim"
        return "private"

    def disp_name(u: str) -> str:
        if u in persons:
            return persons[u][0]
        if u.endswith("@chatroom"):
            return u.split("@")[0] + "群"
        return u

    members = {}
    if os.path.exists(cpath):
        ccon = sqlite3.connect(cpath)
        try:
            for (n,) in ccon.execute(
                    "select count(*) from chatroom_member group by room_id"):
                pass
        except sqlite3.Error:
            pass
        try:
            for rid, cnt in ccon.execute(
                    "select room_id, count(*) from chatroom_member group by room_id"):
                members[rid] = cnt
        except sqlite3.Error:
            pass
        ccon.close()

    # ---------- 消息 ----------
    msg_dbs = []
    for sub in sorted(os.listdir(decrypted_root)):
        d = os.path.join(decrypted_root, sub)
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if fn.startswith("message_") and fn.endswith(".db") and "fts" not in fn:
                msg_dbs.append(os.path.join(d, fn))

    total = 0
    chat_stats = {}
    for mdb in msg_dbs:
        con = sqlite3.connect(mdb)
        con.text_factory = lambda b: b.decode("utf-8", "replace")
        try:
            name2id = {rid: u for rid, u in con.execute("select rowid, user_name from Name2Id")}
        except sqlite3.Error:
            con.close()
            continue
        by_md5 = {}
        for u in name2id.values():
            by_md5[hashlib.md5(u.encode()).hexdigest()] = u
        tabs = [r[0] for r in con.execute(
            "select name from sqlite_master where type='table' and name like 'Msg_%'")]
        rows_buf = []
        for tab in tabs:
            h = tab[4:]
            cu = by_md5.get(h)
            if cu is None:
                continue
            is_group = cu.endswith("@chatroom")
            cname = disp_name(cu)
            try:
                cur = con.execute(
                    f'select local_id, server_id, local_type, real_sender_id, create_time,'
                    f' message_content, compress_content, WCDB_CT_message_content'
                    f' from "{tab}" order by sort_seq')
            except sqlite3.Error:
                continue
            for lid, sid, lt, rsi, ct_, mc, cc, ctflag in cur:
                t, st, _ = classify(lt)
                raw = zstd_maybe(mc, ctflag)
                if not raw and cc:
                    raw = zstd_maybe(cc, 4)
                sender = name2id.get(rsi, "")
                if not sender and not is_group:
                    sender = cu
                sname = persons.get(sender, (sender,))[0] if sender else ""
                kind, txt = extract_text(t, st, raw or "", sender, is_group)
                is_self = 1 if sender == my_wxid else 0
                ts = int(ct_ or 0)
                try:
                    dt = datetime.fromtimestamp(ts, CST)
                except (OverflowError, OSError, ValueError):
                    continue
                rows_buf.append((
                    cu, cname, os.path.basename(mdb), tab, lid, sid, sender, sname,
                    is_self, t, st, kind, ts, dt.strftime("%Y-%m-%d"), dt.hour,
                    dt.weekday(), txt))
                st_key = chat_stats.setdefault(cu, [0, 0, None, None])
                st_key[0] += 1
                if is_self:
                    st_key[1] += 1
                if st_key[2] is None or ts < st_key[2]:
                    st_key[2] = ts
                if st_key[3] is None or ts > st_key[3]:
                    st_key[3] = ts
        dst.executemany(
            "insert or ignore into message(chat_username,chat_name,src_db,src_table,local_id,"
            "server_id,sender,sender_name,is_self,type,subtype,kind,ts,day,hour,weekday,text)"
            " values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows_buf)
        total += len(rows_buf)
        con.close()
        print(f"  {os.path.basename(mdb):<16} 表 {len(tabs):>3}  消息 {len(rows_buf):>6}")

    for u, (cnt, mycnt, first, last) in chat_stats.items():
        dst.execute("insert or replace into chat(username,name,kind,member_count,last_ts)"
                    " values(?,?,?,?,?)",
                    (u, disp_name(u), kind_of(u), members.get(u, 0), last))

    dst.commit()
    dst.executescript("""
        CREATE VIEW v_chat AS
        SELECT c.username, c.name, c.kind, c.member_count,
               (SELECT count(*) FROM message m WHERE m.chat_username=c.username) AS msg_cnt,
               (SELECT count(*) FROM message m WHERE m.chat_username=c.username AND m.is_self=1) AS my_cnt,
               (SELECT min(ts) FROM message m WHERE m.chat_username=c.username) AS first_ts,
               (SELECT max(ts) FROM message m WHERE m.chat_username=c.username) AS last_ts
        FROM chat c;
        CREATE VIEW v_my_text AS
        SELECT * FROM message
        WHERE is_self=1 AND kind='text' AND length(trim(text))>0 AND type=1;
        CREATE VIEW v_all_text AS
        SELECT * FROM message
        WHERE kind='text' AND length(trim(text))>0 AND type=1;
    """)
    # 去重：微信可能把同一批消息滚动复制到多个 message_N.db（换库/压缩时会发生），
    # 同一 server_id 只保留一条；本地消息（server_id=0）按内容+时间兜底。
    before = dst.execute("select count(*) from message").fetchone()[0]
    dst.execute("""
        DELETE FROM message WHERE id NOT IN (
            SELECT MIN(id) FROM message
            GROUP BY chat_username,
                     CASE WHEN server_id IS NOT NULL AND server_id <> 0
                          THEN 'S' || server_id
                          ELSE 'L' || ts || '|' || IFNULL(sender,'') || '|'
                               || IFNULL(substr(text,1,120),'')
                     END
        )
    """)
    after = dst.execute("select count(*) from message").fetchone()[0]
    if before != after:
        print(f"  [i] 跨库去重：{before} -> {after}（移除 {before-after} 条重复）")

    dst.execute("create table if not exists meta(key text primary key, value text)")
    dst.executemany("insert or replace into meta(key,value) values(?,?)", [
        ("my_wxid", my_wxid),
        ("built_at", datetime.now().strftime("%Y-%m-%dT%H:%M:%S")),
        ("source", os.path.abspath(decrypted_root)),
    ])
    dst.commit()
    n_all = dst.execute("select count(*) from message").fetchone()[0]
    n_self = dst.execute("select count(*) from v_my_text").fetchone()[0]
    n_chat = dst.execute("select count(*) from chat").fetchone()[0]
    span = dst.execute("select min(ts), max(ts) from message").fetchone()
    dst.close()
    print(f"\n[✓] 共 {n_all} 条消息 / {n_self} 条我的文本 / {n_chat} 个会话")
    if span[0]:
        print(f"[✓] 时间跨度: {datetime.fromtimestamp(span[0], CST):%Y-%m-%d} ~ "
              f"{datetime.fromtimestamp(span[1], CST):%Y-%m-%d}")
    print(f"[✓] 用时 {time.time()-t0:.1f}s  输出 {out_path}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=default_path("work/decrypted"))
    ap.add_argument("--out", default=default_path("work/wechat.db"))
    ap.add_argument("--me", default=None, help="本人 wxid；默认按账号目录自动推断")
    ap.add_argument("--account-dir", default=None)
    args = ap.parse_args()

    me = args.me
    if not me:
        try:
            _, me = pick_account(args.account_dir)
            print(f"[*] 自动推断本人 wxid: {me}")
        except SystemExit:
            raise SystemExit("无法自动推断本人 wxid，请用 --me 指定（在 contact 表里能查到）")
    build(args.src, args.out, me)
    return 0


if __name__ == "__main__":
    sys.exit(main())