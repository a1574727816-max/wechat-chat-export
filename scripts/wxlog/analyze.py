"""说话方式分析：从 work/wechat.db 生成统计、图表和 Markdown 报告。"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sqlite3
import statistics as st
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from wxlog.paths import default_path as _default  # noqa: E402

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

CJK = re.compile("[\u4e00-\u9fff]")
EMOJI = re.compile(
    "[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F000-\U0001F0FF\U00002B00-\U00002BFF]")
SKIN = "\U0001F3FB\U0001F3FC\U0001F3FD\U0001F3FE\U0001F3FF"


def emojis_of(t: str) -> list[str]:
    out = []
    for e in EMOJI.findall(t):
        if e in SKIN:
            continue
        out.append(e)
    return out
WX_EMOJI = re.compile(r"\[[^\[\]\s]{1,8}\]")
PUNCT = {
    "句号": "。", "逗号": "，", "问号": "？", "感叹号": "！",
    "省略号": "…", "波浪号": "~", "顿号": "、",
}

MODAL = ["啊", "吧", "呢", "嘛", "哈", "呀", "嗯", "噢", "哦", "诶", "啦", "呗",
         "咯", "嘞", "嗷", "喔", "咦", "唉", "嘿", "哇", "草", "艹", "靠"]
SLANG = ["yyds", "xswl", "nsdd", "awsl", "tql", "nb", "666", "emmm", "hhh",
         "233", "orz", "u1s1", "离谱", "破防", "绷", "绝了", "woc", "卧槽",
         "牛逼", "抽象", "麻了", "笑死", "真的", "确实", "有点", "整"]


def pct(a, b):
    return f"{100*a/b:.1f}%" if b else "-"


def q(vals, p):
    if not vals:
        return 0
    vals = sorted(vals)
    k = (len(vals) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(vals) - 1)
    return vals[lo] + (vals[hi] - vals[lo]) * (k - lo)


def ngrams(texts, n, topk=40, min_count=15):
    c = Counter()
    for t in texts:
        for i in range(len(t) - n + 1):
            g = t[i:i + n]
            if not CJK.search(g) or "[" in g or "]" in g:
                continue
            c[g] += 1
    return [(g, v) for g, v in c.most_common(topk * 3) if v >= min_count][:topk]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=_default("work/wechat.db"))
    ap.add_argument("--out", default=_default("reports"))
    ap.add_argument("--csv", default=_default("exports/my_messages.csv"))
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    os.makedirs(os.path.join(args.out, "figs"), exist_ok=True)
    os.makedirs(os.path.dirname(os.path.abspath(args.csv)), exist_ok=True)
    con = sqlite3.connect(args.db)
    con.row_factory = sqlite3.Row

    core = con.execute("""
        select m.*, c.kind as chat_kind from message m
        join v_chat c on c.username = m.chat_username
        where m.is_self=1 and m.kind='text' and m.type=1 and length(trim(m.text))>0
    """).fetchall()
    texts = [r["text"] for r in core]
    lens = [len(t) for t in texts]
    n_my_text = len(texts)

    all_msg = con.execute("select count(*) from message").fetchone()[0]
    my_all = con.execute("select count(*) from message where is_self=1").fetchone()[0]
    span = con.execute("select min(ts),max(ts) from message").fetchone()
    days = con.execute("select count(distinct day) from message where is_self=1").fetchone()[0]
    chats = con.execute("select count(*) from v_chat where msg_cnt>0").fetchone()[0]
    priv = sum(1 for r in core if r["chat_kind"] == "private")
    grp = sum(1 for r in core if r["chat_kind"] == "group")

    kd = con.execute("""select kind,count(*) c from message where is_self=1
                        group by 1 order by c desc""").fetchall()

    L = {
        "mean": st.mean(lens) if lens else 0,
        "median": st.median(lens) if lens else 0,
        "p90": q(lens, 0.9), "max": max(lens) if lens else 0,
        "short5": sum(1 for x in lens if x <= 5) / max(1, len(lens)),
        "short10": sum(1 for x in lens if x <= 10) / max(1, len(lens)),
        "long50": sum(1 for x in lens if x >= 50) / max(1, len(lens)),
    }

    bursts = []
    cur = 0
    prev_ts = None
    for r in con.execute("""select ts, chat_username from message where is_self=1
                            order by chat_username, ts"""):
        if prev_ts is not None and r["ts"] - prev_ts <= 90:
            cur += 1
        else:
            if cur:
                bursts.append(cur)
            cur = 1
        prev_ts = r["ts"]
    if cur:
        bursts.append(cur)

    lat = []
    for chat in con.execute("select username from v_chat where msg_cnt>1"):
        rows = con.execute("""select ts,is_self from message where chat_username=?
                              order by ts""", (chat[0],)).fetchall()
        last_other = None
        for r in rows:
            if r["is_self"] == 0:
                last_other = r["ts"]
            elif last_other is not None:
                d = r["ts"] - last_other
                if 0 < d < 3600:
                    lat.append(d)
                last_other = None

    punct = {}
    for name, ch in PUNCT.items():
        n = sum(t.count(ch) for t in texts)
        punct[name] = (n, n / max(1, n_my_text))
    no_end_punct = sum(1 for t in texts if t and t[-1] not in "。！？!?…~.；;，,")
    end_rates = {
        "句号结尾": sum(1 for t in texts if t.endswith("。")) / max(1, n_my_text),
        "问号结尾": sum(1 for t in texts if t.endswith(("？", "?"))) / max(1, n_my_text),
        "感叹号结尾": sum(1 for t in texts if t.endswith(("！", "!"))) / max(1, n_my_text),
        "无标点结尾": no_end_punct / max(1, n_my_text),
    }

    wx_emoji = Counter()
    uni_emoji = Counter()
    for t in texts:
        wx_emoji.update(WX_EMOJI.findall(t))
        uni_emoji.update(emojis_of(t))
    n_wx_emoji = sum(wx_emoji.values())
    n_uni_emoji = sum(uni_emoji.values())
    sticker_cnt = con.execute(
        "select count(*) from message where is_self=1 and kind='sticker'").fetchone()[0]

    modal = []
    for w in MODAL:
        n = sum(t.count(w) for t in texts)
        if n:
            modal.append((w, n, n / max(1, n_my_text)))
    modal.sort(key=lambda x: -x[1])

    low = [t.lower() for t in texts]
    slang = []
    for w in SLANG:
        n = sum(t.count(w) for t in low)
        if n:
            slang.append((w, n))

    exact = Counter(t.strip() for t in texts if 2 <= len(t.strip()) <= 14)
    top_exact = exact.most_common(25)
    grams2 = ngrams([t for t in texts if len(t) >= 2], 2, 25, 25)
    grams3 = ngrams([t for t in texts if len(t) >= 3], 3, 20, 12)

    hours = [0] * 24
    for (h, c) in con.execute("select hour, count(*) from message where is_self=1 group by 1"):
        hours[h] = c
    wds = [0] * 7
    for (w, c) in con.execute("select weekday, count(*) from message where is_self=1 group by 1"):
        wds[w] = c

    def agg(kind):
        rows = [r for r in core if r["chat_kind"] == kind]
        if not rows:
            return None
        ts = [r["text"] for r in rows]
        ln = [len(t) for t in ts]
        emo = sum(len(WX_EMOJI.findall(t)) + len(emojis_of(t)) for t in ts)
        return {
            "n": len(ts), "len": st.mean(ln), "median": st.median(ln),
            "emoji_rate": emo / max(1, len(ts)),
            "q_rate": sum(1 for t in ts if t.endswith(("？", "?"))) / max(1, len(ts)),
        }

    by_kind = {"private": agg("private"), "group": agg("group")}

    per_chat = con.execute("""
        select c.name, c.kind, c.msg_cnt, c.my_cnt,
               avg(length(m.text)) as avg_len, count(m.text) as text_cnt
        from v_chat c join message m on m.chat_username = c.username
        where m.is_self=1 and m.kind='text' and m.type=1 and length(trim(m.text))>0
        group by c.username having text_cnt>=20
        order by text_cnt desc limit 15""").fetchall()

    longest = con.execute("""select length(text) n, chat_name, replace(substr(text,1,50),char(10),' ') s
                             from message where is_self=1 and kind='text'
                             order by n desc limit 3""").fetchall()

    import random
    rnd = random.Random(20261207)
    pool_priv = [r["text"] for r in core if r["chat_kind"] == "private"
                 and 4 <= len(r["text"]) <= 30]
    pool_grp = [r["text"] for r in core if r["chat_kind"] == "group"
                and 3 <= len(r["text"]) <= 25]
    samp_priv = rnd.sample(pool_priv, min(10, len(pool_priv))) if pool_priv else []
    samp_grp = rnd.sample(pool_grp, min(8, len(pool_grp))) if pool_grp else []

    # ---------------- 图表 ----------------
    figs = {}
    fig, ax = plt.subplots(figsize=(7, 3.6))
    ax.hist([min(l, 60) for l in lens], bins=30, color="#4C8BF5", edgecolor="white")
    ax.set_title("我发出的文本消息长度分布")
    ax.set_xlabel("字数（>=60 归入最后一柱）")
    ax.set_ylabel("消息数")
    fig.tight_layout()
    figs["len"] = os.path.join(args.out, "figs", "len_hist.png")
    fig.savefig(figs["len"], dpi=130)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(7.5, 3.2))
    ax.bar(range(24), hours, color="#F2994A")
    ax.set_xticks(range(0, 24, 2))
    ax.set_title("我发消息的时段分布（UTC+8）")
    ax.set_xlabel("小时")
    ax.set_ylabel("消息数")
    fig.tight_layout()
    figs["hour"] = os.path.join(args.out, "figs", "hour.png")
    fig.savefig(figs["hour"], dpi=130)
    plt.close(fig)

    if grams2:
        labels = [g for g, _ in grams2[:15]][::-1]
        vals = [v for _, v in grams2[:15]][::-1]
        fig, ax = plt.subplots(figsize=(6.4, 4.4))
        ax.barh(labels, vals, color="#27AE60")
        ax.set_title("高频二字片段 Top15")
        fig.tight_layout()
        figs["ngram"] = os.path.join(args.out, "figs", "ngram.png")
        fig.savefig(figs["ngram"], dpi=130)
        plt.close(fig)

    with open(args.csv, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["时间", "会话", "类型", "发送者", "是否我", "内容"])
        for r in con.execute("select ts,chat_name,kind,sender_name,is_self,text from message order by ts"):
            w.writerow([datetime.fromtimestamp(r[0]).strftime("%Y-%m-%d %H:%M:%S"),
                        r[1], r[2], r[3], "我" if r[4] else "对方", r[5]])

    # ---------------- 报告 ----------------
    md = []
    A = md.append
    A("# 我的微信说话方式分析报告\n")
    A(f"> 数据源：本机微信 4.2 本地库，共 {all_msg:,} 条消息（我发出 {my_all:,} 条）\n")
    A(f"> 时间跨度：{datetime.fromtimestamp(span[0]):%Y-%m-%d} ~ {datetime.fromtimestamp(span[1]):%Y-%m-%d}，"
      f"覆盖 {chats} 个会话，我活跃 {days} 天\n")

    A("## 一、总体画像\n")
    A(f"- 我的文本消息 **{n_my_text:,} 条**，日均 **{n_my_text/max(1,days):.1f} 条/活跃日**")
    A(f"- 平均每条 **{L['mean']:.1f} 字**，中位数 **{L['median']:.0f} 字**，90 分位 {L['p90']:.0f} 字，最长 {L['max']} 字")
    A(f"- 短消息（<=5 字）占 **{L['short5']*100:.1f}%**，<=10 字占 {L['short10']*100:.1f}%，>=50 字长段仅 {L['long50']*100:.1f}%")
    A(f"- 私聊 {priv:,} 条 / 群聊 {grp:,} 条（私聊占 {pct(priv, n_my_text)}）")
    if bursts:
        A(f"- 连发习惯：平均每次开口连续发 **{st.mean(bursts):.2f} 条**，最多一次连发 {max(bursts)} 条")
    if lat:
        A(f"- 回复速度：对方发完后我第一条回复，中位间隔 **{st.median(lat):.0f} 秒**，平均 {st.mean(lat):.0f} 秒")
    A("")
    A("非文本表达（我发出）：\n")
    A("| 类型 | 条数 |")
    A("|---|---|")
    kind_cn = {"text": "文字", "sticker": "表情包", "image": "图片", "quote": "引用回复",
               "file": "文件", "miniprogram": "小程序", "video": "视频", "voice": "语音",
               "link": "链接", "app": "公众号/卡片", "forward": "转发", "location": "位置",
               "other": "其他", "system": "系统"}
    for k, c in kd:
        A(f"| {kind_cn.get(k, k)} | {c:,} |")
    A("")

    A("## 二、文字长度与节奏\n")
    A("![长度分布](figs/len_hist.png)\n")
    if bursts:
        A(f"- 一半以上的话说不到 {L['median']:.0f} 字，典型短促、碎、口语化的连发风格")
        A(f"- 一次开口中位连发 {st.median(bursts):.0f} 条，倾向于把一段话拆成多条发送")
    if longest:
        A("- 最长的几条是复制粘贴的日志/代码，属于离群值，不影响上面的中位数结论：")
        for r in longest:
            A(f"  - {r[0]:,} 字（{r[1]}）：`{r[2]}...`")
    A("")

    A("## 三、标点与排版习惯\n")
    A("| 习惯 | 比例 |")
    A("|---|---|")
    for k, v in end_rates.items():
        A(f"| {k} | {v*100:.1f}% |")
    A("")
    A("| 标点 | 出现次数 | 每条消息平均 |")
    A("|---|---|---|")
    for k, (n, avg) in punct.items():
        A(f"| {k} | {n:,} | {avg:.2f} |")
    A("")

    A("## 四、语气词与口头禅\n")
    A("| 语气词 | 次数 | 每 100 条消息 |")
    A("|---|---|---|")
    for w, n, r in modal[:12]:
        A(f"| {w} | {n:,} | {r*100:.1f} |")
    A("")
    if slang:
        A("口头禅/网络用语命中：" + "、".join(f"`{w}`x{n}" for w, n in sorted(slang, key=lambda x: -x[1])[:15]))
        A("")
    A("**最常重复的整句 Top25**（原样发过的句子）：\n")
    A("| 句子 | 次数 |")
    A("|---|---|")
    for s, c in top_exact:
        A(f"| {s} | {c} |")
    A("")
    if grams2:
        A("![高频片段](figs/ngram.png)\n")
        A("高频二字片段 Top15：" + "、".join(f"`{g}`({v})" for g, v in grams2[:15]))
        A("")
    if grams3:
        A("高频三字片段 Top12：" + "、".join(f"`{g}`({v})" for g, v in grams3[:12]))
        A("")

    A("## 五、表情使用\n")
    A(f"- 微信内建表情 `[xxx]` 共 **{n_wx_emoji:,} 次**（平均每 {n_my_text/max(1,n_wx_emoji):.1f} 条文字用一次）")
    A(f"- Unicode emoji **{n_uni_emoji:,} 次**")
    A(f"- 表情包（独立表情消息）**{sticker_cnt:,} 条**")
    A("")
    if wx_emoji:
        A("最常用的内建表情：" + "、".join(f"`{e}`x{c}" for e, c in wx_emoji.most_common(15)))
        A("")
    if uni_emoji:
        A("最常用的 emoji：" + "、".join(f"`{e}`x{c}" for e, c in uni_emoji.most_common(12)))
        A("")

    A("## 六、作息与时段\n")
    A("![时段](figs/hour.png)\n")
    night = hours[1] + hours[2] + hours[3]
    morning = hours[6] + hours[7] + hours[8]
    A(f"- 最活跃时段：" + "、".join(f"{h} 点" for h in sorted(range(24), key=lambda h: -hours[h])[:3]))
    A(f"- 深夜（1–3 点）{night:,} 条，早间（6–8 点）{morning:,} 条")
    A(f"- 周一至周日：" + " / ".join(f"{c:,}" for c in wds))
    A("")

    A("## 七、不同对象下的说话方式\n")
    A("| 场景 | 文本条数 | 平均字数 | 中位字数 | 表情/条 | 问号结尾率 |")
    A("|---|---|---|---|---|---|")
    for k, cn in (("private", "私聊"), ("group", "群聊")):
        v = by_kind.get(k)
        if v:
            A(f"| {cn} | {v['n']:,} | {v['len']:.1f} | {v['median']:.0f} | "
              f"{v['emoji_rate']:.2f} | {v['q_rate']*100:.1f}% |")
    A("")
    A("聊天最多的 15 个会话（按我的文本条数）：\n")
    A("| 会话 | 类型 | 我的文本 | 会话总消息 | 我平均字数 |")
    A("|---|---|---|---|---|")
    for r in per_chat:
        A(f"| {r[0]} | {'群' if r[1]=='group' else '私聊'} | {r[5]:,} | {r[2]:,} | {r[4]:.1f} |")
    A("")

    A("## 八、风格结论\n")
    bullets = []
    if L["median"] <= 12:
        bullets.append(f"极短句风格：中位 {L['median']:.0f} 字，把想法拆成多条弹出去")
    if end_rates["无标点结尾"] > 0.4:
        bullets.append(f"{end_rates['无标点结尾']*100:.0f}% 的消息结尾不带标点，句号几乎不用"
                       f"（仅 {end_rates['句号结尾']*100:.1f}% 用句号）")
    if modal:
        bullets.append(f"语气词高频：" + "、".join(w for w, _, _ in modal[:3]) +
                       f"，其中「{modal[0][0]}」每 100 条出现 {modal[0][2]*100:.0f} 次")
    if top_exact:
        bullets.append("常用短句：" + "、".join(f"「{s}」" for s, _ in top_exact[:6]))
    if by_kind.get("group") and by_kind.get("private"):
        g, p_ = by_kind["group"], by_kind["private"]
        diff = "更短更随意" if g["len"] < p_["len"] else "更长"
        bullets.append(f"群聊比私聊{diff}（{g['len']:.1f} vs {p_['len']:.1f} 字/条）")
    if bursts:
        bullets.append(f"连发癖：一次开口平均 {st.mean(bursts):.2f} 条，最长 {max(bursts)} 条连击")
    if sticker_cnt:
        bullets.append(f"表情包重度使用：{sticker_cnt:,} 条表情包消息，约占我全部消息的 "
                       f"{pct(sticker_cnt, my_all)}")
    for b in bullets:
        A(f"- {b}")
    A("")

    A("## 九、代表性语料（随机抽样，原样输出）\n")
    if samp_priv:
        A("**私聊里我常说的短句：**\n")
        for s in samp_priv:
            A(f"- {s}")
        A("")
    if samp_grp:
        A("**群聊里我常说的短句：**\n")
        for s in samp_grp:
            A(f"- {s}")
        A("")
    A("> 这些句子是随机抽样的真实发言，可用于训练/对齐你自己的说话风格模型。\n")

    A("## 十、数据文件\n")
    A(f"- 分析数据库：`{os.path.abspath(args.db)}`（表 `message` / `chat` / `person`，视图 `v_my_text`）")
    A(f"- 全量导出：`{os.path.abspath(args.csv)}`")
    A("- 常用 SQL 见 `README.md`")

    report_path = os.path.join(args.out, "style_report.md")
    with open(report_path, "w", encoding="utf-8") as f:
        f.write("\n".join(md))

    summary = {
        "my_text": n_my_text, "all_msg": all_msg, "mean_len": round(L["mean"], 2),
        "median_len": L["median"], "bursts_mean": round(st.mean(bursts), 2) if bursts else None,
        "reply_median_s": round(st.median(lat), 1) if lat else None,
        "no_punct_end": round(end_rates["无标点结尾"], 3),
        "top_modal": [(w, n) for w, n, _ in modal[:5]],
        "top_exact": top_exact[:10],
        "wx_emoji_total": n_wx_emoji, "sticker": sticker_cnt,
    }
    with open(os.path.join(args.out, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    print(f"[OK] report: {report_path}")
    print(f"[OK] figs:   {os.path.join(args.out, 'figs')}")
    print(f"[OK] csv:    {args.csv}")
    try:
        from wxlog.mdhtml import convert
        hp = convert(report_path, os.path.join(args.out, "style_report.html"),
                     "我的微信说话方式分析报告")
        print(f"[OK] html:   {hp}")
    except Exception as e:  # pragma: no cover
        print(f"[!] html 生成失败: {e}")
    print(json.dumps(summary, ensure_ascii=False, indent=2)[:1500])
    return 0


if __name__ == "__main__":
    sys.exit(main())