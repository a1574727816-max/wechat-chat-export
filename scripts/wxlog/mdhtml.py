"""极简 Markdown -> 单文件 HTML（只支持本报告用到的语法）。"""
from __future__ import annotations

import html
import os
import re

CSS = """
:root{--fg:#1f2328;--muted:#57606a;--line:#d0d7de;--accent:#2563eb;--bg:#ffffff;--soft:#f6f8fa}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);
 font-family:-apple-system,"Segoe UI","Microsoft YaHei",system-ui,sans-serif;
 line-height:1.75;font-size:16px}
main{max-width:860px;margin:0 auto;padding:48px 24px 96px}
h1{font-size:30px;margin:0 0 8px;letter-spacing:-.5px}
h2{font-size:21px;margin:44px 0 12px;padding-top:14px;border-top:1px solid var(--line)}
h1+h2{border-top:none}
blockquote{margin:12px 0;padding:10px 16px;background:var(--soft);
 border-left:3px solid var(--accent);color:var(--muted);border-radius:0 6px 6px 0}
blockquote p{margin:4px 0}
table{border-collapse:collapse;width:100%;margin:14px 0;font-size:15px}
th,td{border:1px solid var(--line);padding:7px 12px;text-align:left}
th{background:var(--soft);font-weight:600}
tr:nth-child(even) td{background:#fafbfc}
img{max-width:100%;border:1px solid var(--line);border-radius:8px;margin:10px 0}
code{background:var(--soft);padding:1px 5px;border-radius:4px;font-size:13.5px;
 font-family:ui-monospace,Consolas,monospace}
ul{padding-left:22px}
li{margin:4px 0}
hr{border:none;border-top:1px solid var(--line);margin:32px 0}
.muted{color:var(--muted)}
"""


def inline(s: str) -> str:
    s = html.escape(s, quote=False)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", r'<img alt="\1" src="\2">', s)
    return s


def convert(md_path: str, html_path: str, title: str = "报告") -> str:
    out = []
    lines = open(md_path, encoding="utf-8").read().split("\n")
    i = 0
    in_list = False

    def close_list():
        nonlocal in_list
        if in_list:
            out.append("</ul>")
            in_list = False

    while i < len(lines):
        ln = lines[i]
        s = ln.strip()
        if not s:
            close_list()
            i += 1
            continue
        if s.startswith("|") and i + 1 < len(lines) and set(lines[i + 1].strip()) <= set("|-: "):
            close_list()
            header = [c.strip() for c in s.strip("|").split("|")]
            i += 2
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            out.append("<table><thead><tr>" +
                       "".join(f"<th>{inline(c)}</th>" for c in header) + "</tr></thead><tbody>")
            for r in rows:
                out.append("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>")
            out.append("</tbody></table>")
            continue
        if s.startswith("### "):
            close_list(); out.append(f"<h3>{inline(s[4:])}</h3>")
        elif s.startswith("## "):
            close_list(); out.append(f"<h2>{inline(s[3:])}</h2>")
        elif s.startswith("# "):
            close_list(); out.append(f"<h1>{inline(s[2:])}</h1>")
        elif s.startswith("> "):
            close_list()
            buf = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                buf.append(inline(lines[i].strip().lstrip(">").strip()))
                i += 1
            out.append("<blockquote>" + "".join(f"<p>{b}</p>" for b in buf if b) + "</blockquote>")
            continue
        elif s.startswith("- "):
            if not in_list:
                out.append("<ul>"); in_list = True
            out.append(f"<li>{inline(s[2:])}</li>")
        elif s.startswith("!["):
            close_list(); out.append(inline(s))
        elif s in ("---", "***"):
            close_list(); out.append("<hr>")
        else:
            close_list(); out.append(f"<p>{inline(s)}</p>")
        i += 1
    close_list()

    doc = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)}</title><style>{CSS}</style></head>
<body><main>{chr(10).join(out)}</main></body></html>"""
    os.makedirs(os.path.dirname(os.path.abspath(html_path)), exist_ok=True)
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(doc)
    return html_path