"""暴力定位 SQLCipher 密钥：遍历 Weixin.exe 可写内存，找能解开首页的 32 字节密钥。

微信 4.1+ 不再把密钥以 x'<hex>' 明文缓存在内存里，但 SQLCipher 解密每页都必须用到
派生后的 32 字节 AES 密钥，所以它一定以二进制形式存在于进程内存中。
逐个候选做一次 AES-CBC 单块解密，命中 "SQLite format 3\\0" 即可。

用法(需管理员):
    python -m wxlog.bruteforce_key [--account-dir <账号目录>] --out work/keys_force.json [--stride 8] [--workers 8]
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import json
import multiprocessing as mp
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from wxlog.paths import pick_account  # noqa: E402
from wxlog.sqlcipher import check_key  # noqa: E402

MEM_COMMIT = 0x1000
PAGE_READWRITE = 0x04
PAGE_WRITECOPY = 0x08
PAGE_EXECUTE_READWRITE = 0x40
PAGE_GUARD = 0x100
MAGIC = b"SQLite format 3\x00"
CHUNK = 8 * 1024 * 1024
OVERLAP = 64

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


class MBI(ctypes.Structure):
    _fields_ = [
        ("BaseAddress", ctypes.c_ulonglong),
        ("AllocationBase", ctypes.c_ulonglong),
        ("AllocationProtect", wt.DWORD),
        ("__a1", wt.DWORD),
        ("RegionSize", ctypes.c_ulonglong),
        ("State", wt.DWORD),
        ("Protect", wt.DWORD),
        ("Type", wt.DWORD),
        ("__a2", wt.DWORD),
    ]


def list_regions(handle) -> list[tuple[int, int]]:
    addr = 0
    mbi = MBI()
    out = []
    while True:
        r = kernel32.VirtualQueryEx(ctypes.c_void_p(handle), ctypes.c_void_p(addr),
                                    ctypes.byref(mbi), ctypes.sizeof(mbi))
        if not r:
            break
        base, size = mbi.BaseAddress, mbi.RegionSize
        if (mbi.State == MEM_COMMIT and not (mbi.Protect & PAGE_GUARD)
                and mbi.Protect in (PAGE_READWRITE, PAGE_WRITECOPY, PAGE_EXECUTE_READWRITE)):
            out.append((base, size))
        addr = base + size
        if addr >= 0x7FFFFFFFFFFF:
            break
    return out


def weixin_pids() -> list[int]:
    import psutil
    pids = []
    for p in psutil.process_iter(["pid", "name", "memory_info"]):
        if (p.info.get("name") or "").lower() == "weixin.exe":
            pids.append(p.info["pid"])
    pids.sort(key=lambda pid: -psutil.Process(pid).memory_info().rss)
    return pids


def worker(job: dict) -> int:
    import pymem
    from Crypto.Cipher import AES
    pid = job["pid"]
    ct, page1 = job["ct"], job["page1"]
    stride = job["stride"]
    regions = job["regions"]
    hits_path = job["hits_path"]
    log_path = job["log_path"]

    try:
        pm = pymem.Pymem()
        pm.open_process_from_id(pid)
    except Exception as e:
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(f"[w{job['wid']}] open {pid} failed: {e}\n")
        return 0

    checked = 0
    found = 0
    t0 = time.time()
    aes_new = AES.new
    magic_int = int.from_bytes(MAGIC, "big")
    zero_iv = b"\x00" * 16
    for base, size in regions:
        off = 0
        while off < size:
            n = min(CHUNK, size - off)
            try:
                buf = pm.read_bytes(base + off, n)
            except Exception:
                off += n
                continue
            limit = len(buf) - 32
            o = 0
            while o <= limit:
                # 未知 IV/布局：先算出原始块解密结果 D，要求存在某处 IV 使得 D^IV==MAGIC
                d = aes_new(buf[o:o + 32], AES.MODE_CBC, zero_iv).decrypt(ct)
                needle = (int.from_bytes(d, "big") ^ magic_int).to_bytes(16, "big")
                if page1.find(needle) >= 0:
                    found += 1
                    with open(hits_path, "a", encoding="utf-8") as f:
                        f.write(f"{pid}\t{base + off + o:#x}\t{buf[o:o+32].hex()}\n")
                o += stride
                checked += 1
            off += max(1, n - OVERLAP)
            if n <= OVERLAP:
                break
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(f"[w{job['wid']}] pid={pid} base={base:#x} size={size/1e6:.1f}MB "
                    f"checked={checked/1e6:.1f}M hits={found} {time.time()-t0:.0f}s\n")
    return found


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--account-dir", default=None)
    ap.add_argument("--out", default="work/keys_force.json")
    ap.add_argument("--stride", type=int, default=8)
    ap.add_argument("--workers", type=int, default=0)
    args = ap.parse_args()

    acct, _wxid = pick_account(args.account_dir)
    probe = os.path.join(str(acct), "db_storage", "message", "message_0.db")
    with open(probe, "rb") as f:
        page1 = f.read(4096)
    ct = page1[16:32]

    pids = weixin_pids()
    if not pids:
        print("Weixin.exe is not running")
        return 3
    print(f"weixin pids: {pids}")

    import pymem
    tasks = []
    total = 0
    for pid in pids:
        pm = pymem.Pymem()
        try:
            pm.open_process_from_id(pid)
        except Exception as e:
            print(f"  pid {pid}: open failed {e}")
            continue
        regs = list_regions(pm.process_handle)
        total += sum(s for _, s in regs)
        tasks.extend((pid, b, s) for b, s in regs)
    print(f"regions={len(tasks)} total={total/1024/1024:.1f} MB, candidates~{total//args.stride/1e6:.1f}M")

    workers = args.workers or min(16, max(2, (os.cpu_count() or 4)))
    # 按字节数均衡切分
    buckets = [[] for _ in range(workers)]
    load = [0] * workers
    for pid, b, s in sorted(tasks, key=lambda t: -t[2]):
        i = load.index(min(load))
        buckets[i].append((pid, b, s))
        load[i] += s

    os.makedirs("work", exist_ok=True)
    hits_path = "work/force_hits.txt"
    log_path = "work/force_scan.log"
    open(hits_path, "w").close()
    open(log_path, "w").close()

    jobs = []
    for wid, bucket in enumerate(buckets):
        by_pid: dict[int, list] = {}
        for pid, b, s in bucket:
            by_pid.setdefault(pid, []).append((b, s))
        for pid, regs in by_pid.items():
            jobs.append({"wid": wid, "pid": pid, "regions": regs, "ct": ct, "page1": page1,
                         "stride": args.stride, "hits_path": hits_path, "log_path": log_path})

    print(f"starting {len(jobs)} jobs on {workers} workers, stride={args.stride} ...")
    t0 = time.time()
    ctx = mp.get_context("spawn")
    with ctx.Pool(processes=workers) as pool:
        pool.map(worker, jobs)
    dt = time.time() - t0
    print(f"scan done in {dt:.1f}s")

    hits = []
    if os.path.exists(hits_path):
        with open(hits_path) as f:
            for line in f:
                parts = line.strip().split("\t")
                if len(parts) == 3:
                    hits.append(bytes.fromhex(parts[2]))
    uniq = []
    for h in hits:
        if h not in uniq:
            uniq.append(h)

    from Crypto.Cipher import AES
    magic_int = int.from_bytes(MAGIC, "big")
    verified = []
    for k in uniq:
        d = AES.new(k, AES.MODE_CBC, b"\x00" * 16).decrypt(ct)
        needle = (int.from_bytes(d, "big") ^ magic_int).to_bytes(16, "big")
        pos = page1.find(needle)
        print(f"  key={k.hex()}  iv_offset={pos}  reserve={4096 - pos if pos >= 0 else '?'}")
        verified.append(k)
    print(f"raw hits={len(hits)} unique={len(uniq)}")

    if not verified:
        print("NOT FOUND. 可以尝试 --stride 1（更慢），或改用其他方案。")
        return 4

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump({"found_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                   "probe_db": probe,
                   "stride": args.stride,
                   "keys": [k.hex() for k in verified]}, f, indent=2)
    print("keys:")
    for k in verified:
        print("  " + k.hex())
    print(f"saved to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

