"""定位微信账号数据目录与本人 wxid（不写死任何账号）。"""
from __future__ import annotations

import glob
import os
import re
from pathlib import Path

ACCOUNT_RE = re.compile(r"^(wxid_[0-9A-Za-z]{6,})_[0-9a-fA-F]{4}$")


def repo_root() -> Path:
    """仓库根目录（scripts/wxlog/paths.py 往上两级）。"""
    return Path(__file__).resolve().parents[2]


def default_path(rel: str) -> str:
    """把 work/xxx 这类相对路径锚定到仓库根目录，而不是当前工作目录。"""
    return str(repo_root() / rel)


def data_roots() -> list[Path]:
    roots: list[Path] = []
    home = Path(os.environ.get("USERPROFILE") or Path.home())
    for p in (home / "Documents" / "xwechat_files",
              home / "Documents" / "WeChat Files"):
        if p.is_dir():
            roots.append(p)
    # 微信自己的 ini 里会记录自定义数据目录
    cfg = Path(os.environ.get("APPDATA", "")) / "Tencent" / "xwechat" / "config"
    if cfg.is_dir():
        for ini in glob.glob(str(cfg / "*.ini")):
            for enc in ("utf-8", "gbk"):
                try:
                    first = Path(ini).read_text(encoding=enc, errors="strict").splitlines()[0].strip()
                except Exception:
                    continue
                if first and Path(first).is_dir():
                    cand = Path(first) / "xwechat_files"
                    if cand.is_dir() and cand not in roots:
                        roots.append(cand)
                break
    return roots


def account_dirs() -> list[Path]:
    out: list[Path] = []
    for root in data_roots():
        for p in root.iterdir():
            if p.is_dir() and (p / "db_storage").is_dir():
                out.append(p)
    out.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return out


def wxid_of(account_dir: Path) -> str:
    m = ACCOUNT_RE.match(account_dir.name)
    if m:
        return m.group(1)
    # 没有 _xxxx 后缀时，退化为去掉最后一段
    return account_dir.name.rsplit("_", 1)[0]


def pick_account(explicit: str | None = None) -> tuple[Path, str]:
    """返回 (账号目录, 本人 wxid)。显式指定优先，否则取最近修改的账号。"""
    if explicit:
        p = Path(explicit).expanduser().resolve()
        if not (p / "db_storage").is_dir():
            # 允许直接传 db_storage
            if p.name == "db_storage" and p.is_dir():
                p = p.parent
            else:
                raise SystemExit(f"不是有效的微信账号目录（缺少 db_storage）: {p}")
        return p, wxid_of(p)

    cands = account_dirs()
    if not cands:
        raise SystemExit(
            "没找到微信数据目录。请确认：\n"
            "  1) 已在电脑上登录过微信 4.x\n"
            "  2) 数据目录在 文档\\xwechat_files 下\n"
            "  3) 或者用 --account-dir 手动指定"
        )
    if len(cands) > 1:
        print("[*] 发现多个账号，选最近修改的那个：")
        for c in cands:
            print(f"    - {c}")
    return cands[0], wxid_of(cands[0])


def db_storage(account_dir: Path) -> Path:
    return account_dir / "db_storage"