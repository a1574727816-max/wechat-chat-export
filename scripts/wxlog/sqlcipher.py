"""SQLCipher 4 页面级解密 —— 用于微信 4.x 的 db_storage/*.db。

微信 4.x 用 SQLCipher 4(AES-256-CBC + HMAC-SHA512) 加密整库。
密钥是 32 字节裸密钥(raw key)，以明文形式 `x'<64 hex>'` 常驻在 Weixin.exe 进程内存里。

页面布局(SQLCipher 4, reserve = 80):
    文件第 1 页:  [salt 16B][ctext page_size-96][iv 16B][hmac 64B]
    其余页:       [ctext page_size-80][iv 16B][hmac 64B]
    明文第 1 页的前 16 字节本来是 "SQLite format 3\0"，被 salt 覆盖，
    所以解密时把 salt 换回 magic 即可得到一个标准 SQLite 文件。
"""
from __future__ import annotations

import hashlib
import hmac
import os

from Crypto.Cipher import AES

PAGE_SZ = 4096
SALT_SZ = 16
IV_SZ = 16
HMAC_SZ = 64
RESERVE_SZ = (IV_SZ + HMAC_SZ + 15) // 16 * 16  # 80
MAGIC = b"SQLite format 3\x00"
KEY_SZ = 32
PAGE1_HMAC_MSG = (1).to_bytes(4, "little")


def mac_key(key: bytes, salt: bytes) -> bytes:
    mac_salt = bytes(b ^ 0x3A for b in salt)
    return hashlib.pbkdf2_hmac("sha512", key, mac_salt, 2, KEY_SZ)


def check_key(page1_blob: bytes, key: bytes) -> bool:
    """用第 1 页的 HMAC 校验密钥是否正确。page1_blob = 文件前 4096 字节。"""
    if len(page1_blob) < PAGE_SZ or len(key) != KEY_SZ:
        return False
    salt = page1_blob[:SALT_SZ]
    p1 = page1_blob[SALT_SZ:PAGE_SZ]  # 4080B
    h = hmac.new(mac_key(key, salt), digestmod="sha512")
    h.update(p1[: PAGE_SZ - SALT_SZ - RESERVE_SZ + IV_SZ])
    h.update(PAGE1_HMAC_MSG)
    return hmac.compare_digest(h.digest(), p1[-RESERVE_SZ + IV_SZ:][:HMAC_SZ])


def _decrypt_stream(src: bytes, key: bytes):
    """返回明文页列表(每页 PAGE_SZ 字节，第 1 页以 magic 开头)。"""
    pages = []
    total = len(src)
    # 第 1 页
    p1 = src[SALT_SZ:PAGE_SZ]
    iv = p1[-RESERVE_SZ:][:IV_SZ]
    plain = AES.new(key, AES.MODE_CBC, iv).decrypt(p1[:-RESERVE_SZ])
    pages.append(MAGIC + plain + p1[-RESERVE_SZ:])
    off = PAGE_SZ
    while off < total:
        chunk = src[off:off + PAGE_SZ]
        if len(chunk) < PAGE_SZ:
            break  # 尾部不完整的页，丢弃
        iv = chunk[-RESERVE_SZ:][:IV_SZ]
        plain = AES.new(key, AES.MODE_CBC, iv).decrypt(chunk[:-RESERVE_SZ])
        pages.append(plain + chunk[-RESERVE_SZ:])
        off += PAGE_SZ
    return pages


def decrypt_db(src_path: str, out_path: str, key: bytes, progress=None) -> bool:
    """解密单个数据库。返回 True 表示成功。"""
    with open(src_path, "rb") as f:
        src = f.read()
    if len(src) < PAGE_SZ or not check_key(src[:PAGE_SZ], key):
        return False
    pages = _decrypt_stream(src, key)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "wb") as f:
        for p in pages:
            f.write(p)
    return True


def page_size_of(path: str) -> int:
    import sqlite3
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return con.execute("PRAGMA page_size").fetchone()[0]
    finally:
        con.close()


# ---------------------------------------------------------------- self test
def _encrypt_for_test(plain_path: str, out_path: str, key: bytes, salt: bytes | None = None):
    """把普通 sqlite 文件加密成 SQLCipher 格式，仅用于自测。"""
    with open(plain_path, "rb") as f:
        data = f.read()
    if len(data) % PAGE_SZ:
        raise ValueError("test db 必须是 4096 的整数倍")
    salt = salt or os.urandom(SALT_SZ)
    mk = mac_key(key, salt)
    out = bytearray()
    for idx in range(0, len(data), PAGE_SZ):
        page = data[idx:idx + PAGE_SZ]
        if idx == 0:
            body = page[SALT_SZ:PAGE_SZ - RESERVE_SZ]
            iv = os.urandom(IV_SZ)
            ct = AES.new(key, AES.MODE_CBC, iv).encrypt(body)
            blk = salt + ct + iv
            h = hmac.new(mk, digestmod="sha512")
            h.update(ct + iv)
            h.update(PAGE1_HMAC_MSG)
            blk = blk + h.digest()
        else:
            body = page[:PAGE_SZ - RESERVE_SZ]
            iv = os.urandom(IV_SZ)
            ct = AES.new(key, AES.MODE_CBC, iv).encrypt(body)
            h = hmac.new(mk, digestmod="sha512")
            h.update(ct + iv)
            h.update((idx // PAGE_SZ + 1).to_bytes(4, "little"))
            blk = ct + iv + h.digest()
        out += blk
    with open(out_path, "wb") as f:
        f.write(bytes(out))
    return salt


def self_test(tmpdir: str) -> None:
    """往返测试：随机页 -> 加密 -> 校验密钥 -> 解密 -> 逐字节比对。

    注意：这里不校验 SQLite 可打开性。真实 SQLCipher 库里每页有 80 字节
    reserved 区，普通 sqlite3 建出来的库 reserved=0，直接用会误判为 malformed。
    真实库的布局由 check_key 的 HMAC 校验 + 解密后的 PRAGMA integrity_check 保证。
    """
    import random

    key = os.urandom(KEY_SZ)
    n_pages = 12
    plain = bytearray()
    plain += MAGIC + bytes(random.getrandbits(8) for _ in range(PAGE_SZ - 16))
    for _ in range(n_pages - 1):
        plain += bytes(random.getrandbits(8) for _ in range(PAGE_SZ))

    enc_path = os.path.join(tmpdir, "enc.db")
    dec_path = os.path.join(tmpdir, "dec.db")
    plain_path = os.path.join(tmpdir, "plain.db")
    with open(plain_path, "wb") as f:
        f.write(plain)
    salt = _encrypt_for_test(plain_path, enc_path, key)

    blob = open(enc_path, "rb").read()
    assert len(blob) == n_pages * PAGE_SZ, "密文长度不对"
    assert check_key(blob[:PAGE_SZ], key), "自测失败: 正确密钥未通过 HMAC"
    assert not check_key(blob[:PAGE_SZ], os.urandom(KEY_SZ)), "自测失败: 错误密钥竟然通过"
    assert not check_key(blob[:PAGE_SZ], key[:-1] + bytes([key[-1] ^ 1])), "自测失败: 篡改密钥竟然通过"

    assert decrypt_db(enc_path, dec_path, key), "自测失败: decrypt_db 返回 False"
    with open(dec_path, "rb") as f:
        back = f.read()
    assert len(back) == len(plain), "自测失败: 明文长度不一致"
    usable = PAGE_SZ - RESERVE_SZ
    assert back[:16] == MAGIC, "自测失败: 首页 magic 不对"
    assert back[16:PAGE_SZ - RESERVE_SZ] == bytes(plain[16:PAGE_SZ - RESERVE_SZ]), "自测失败: 首页数据不一致"
    for i in range(1, n_pages):
        s = i * PAGE_SZ
        assert back[s:s + usable] == bytes(plain[s:s + usable]), f"自测失败: 第 {i+1} 页数据不一致"
    print(f"[self-test] OK  页数={n_pages}  盐值={salt.hex()}  往返页数据一致(跳过 80B reserved 区)")


if __name__ == "__main__":
    import tempfile
    from pathlib import Path
    d = Path(__file__).resolve().parent.parent / ".tmp"
    d.mkdir(parents=True, exist_ok=True)
    self_test(str(d))