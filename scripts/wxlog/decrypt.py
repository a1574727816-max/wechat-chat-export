"""按密钥文件批量解密 db_storage 下的所有数据库。"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from wxlog.paths import default_path, pick_account  # noqa: E402
from wxlog.sqlcipher import check_key, decrypt_db  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--keys", default=default_path("work/all_keys.json"))
    ap.add_argument("--out", default=default_path("work/decrypted"))
    ap.add_argument("--account-dir", default=None, help="密钥文件里没记 _db_dir 时用")
    ap.add_argument("--only", default=None, help="只解指定库（相对路径，逗号分隔）")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    keys_path = Path(args.keys)
    if not keys_path.exists():
        print(f"[!] 找不到密钥文件 {keys_path}，先跑：python -m wxlog.extract_key")
        return 2

    keys = json.loads(keys_path.read_text(encoding="utf-8"))
    db_dir = keys.pop("_db_dir", None)
    if not db_dir:
        acct, _ = pick_account(args.account_dir)
        db_dir = str(acct / "db_storage")
    db_dir = Path(db_dir)

    wanted = {w.strip() for w in args.only.split(",")} if args.only else None
    items = [(rel, info) for rel, info in keys.items()
             if not rel.startswith("_") and (not wanted or rel.replace("\\", "/") in wanted)]
    items.sort(key=lambda x: x[1].get("size_mb", 0))

    t0 = time.time()
    ok = fail = skip = 0
    for rel, info in items:
        src = db_dir / rel
        dst = Path(args.out) / rel
        if dst.exists() and not args.force:
            skip += 1
            continue
        if not src.exists():
            print(f"  [!!] 源文件不存在: {rel}")
            fail += 1
            continue
        key = bytes.fromhex(info["enc_key"])
        with open(src, "rb") as f:
            head = f.read(4096)
        if not check_key(head, key):
            print(f"  [!!] {rel:<34} HMAC 校验失败（密钥和库对不上）")
            fail += 1
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        t1 = time.time()
        if decrypt_db(str(src), str(dst), key):
            try:
                con = sqlite3.connect(f"file:{dst}?mode=ro", uri=True)
                tabs = [r[0] for r in con.execute(
                    "select name from sqlite_master where type='table'")]
                con.close()
                print(f"  [ok] {rel:<34} {info.get('size_mb', 0):6.1f}MB "
                      f"{time.time()-t1:5.1f}s  表数={len(tabs)}")
                ok += 1
            except Exception as e:
                print(f"  [!!] {rel} 解密后打不开: {e}")
                fail += 1
        else:
            fail += 1

    print(f"\n[OK] 成功 {ok} / 失败 {fail} / 跳过 {skip}，用时 {time.time()-t0:.1f}s")
    print(f"[OK] 输出目录: {Path(args.out).resolve()}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())