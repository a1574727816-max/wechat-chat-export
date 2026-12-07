"""提取微信数据库密钥（调用 vendor 里的只读内存扫描实现）。

微信 4.0.x: 密钥以 x'<64hex>' 明文常驻内存，直接扫描即可。
微信 4.1+ : 密钥放在 com.Tencent.WCDB.Config.Cipher 配置对象里（掩码混淆），
            需要定位对象后解掩码，再用每个库首页的 HMAC 校验。

必须：微信已登录并保持运行；以管理员身份运行。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from wxlog.paths import default_path, pick_account  # noqa: E402

VENDOR = Path(__file__).resolve().parents[1] / "vendor" / "wcdb_key_tool_windows.py"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--account-dir", default=None)
    ap.add_argument("--out", default=default_path("work/all_keys.json"))
    ap.add_argument("--pass-through", action="store_true", help="把 vendor 的输出也打出来")
    args = ap.parse_args()

    if not VENDOR.exists():
        print(f"[!] 缺少 {VENDOR}")
        return 2
    acct, wxid = pick_account(args.account_dir)
    print(f"[*] 账号目录: {acct}")
    print(f"[*] 本人 wxid: {wxid}")

    if not _is_admin():
        print("[!] 当前不是管理员，读取微信进程内存大概率会失败。"
              "请用管理员身份重新打开终端再运行。")

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, str(VENDOR), "extract",
           "--db-dir", str(acct / "db_storage"),
           "--output", str(Path(args.out).resolve())]
    env = dict(os.environ, PYTHONIOENCODING='utf-8')
    r = subprocess.run(cmd, capture_output=not args.pass_through, text=True,
                       encoding='utf-8', errors='replace', env=env)
    if not args.pass_through and r.stdout:
        print(r.stdout[-2000:])

    p = Path(args.out)
    if not p.exists():
        print("[!] 没生成密钥文件。常见原因：微信未登录 / 不是管理员 / 微信版本又改了密钥存放方式。")
        print("    可以试 `python -m wxlog.bruteforce_key` 做暴力匹配，或看 references/key-extraction.md")
        return 1
    data = json.loads(p.read_text(encoding="utf-8"))
    n = len([k for k in data if not k.startswith("_")])
    print(f"\n[OK] 已拿到 {n} 个数据库的密钥 -> {p}")
    print(f"[i] 账号目录记在 _db_dir: {data.get('_db_dir')}")
    return 0


def _is_admin() -> bool:
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


if __name__ == "__main__":
    sys.exit(main())