# SQLCipher 4 页面格式与解密

微信 4.x 用的就是标准 SQLCipher 4：AES-256-CBC + HMAC-SHA512，页大小 4096。

## 参数

| 项 | 值 |
|---|---|
| 页大小 | 4096 |
| 保留区 | **80 字节** = IV(16) + HMAC(64)，位于每页尾部 |
| 可用区 | 4096 - 16(首页盐) - 80 |
| KDF（口令路线） | PBKDF2-HMAC-SHA512，256000 轮，dklen=32 |
| HMAC key | `PBKDF2-HMAC-SHA512(key, salt ^ 0x3a, 2, 32)` |
| HMAC 输入 | `密文片段 || IV || LE32(页号)` |

## 页面布局

```text
文件第 1 页（4096B）
  [0:16]      salt（随机，覆盖掉原本的 "SQLite format 3\0"）
  [16:4016]   密文（4000 字节，明文页的 [16:4016]）
  [4016:4032] IV
  [4032:4096] HMAC-SHA512

其余页
  [0:4016]    密文（4016 字节）
  [4016:4032] IV
  [4032:4096] HMAC
```

关键点：**首页的 SQLite 文件头前 16 字节被盐值占了**，所以解密时把盐换回 `b"SQLite format 3\0"`，拼出 4096 字节的首页即可，偏移不用动。

## HMAC 校验（判断密钥对不对的唯一可靠方法）

```python
salt = page1[:16]
mac_key = hashlib.pbkdf2_hmac("sha512", key, bytes(b ^ 0x3a for b in salt), 2, 32)
h = hmac.new(mac_key, digestmod="sha512")
h.update(page1[16:4016])                 # 密文 + IV
h.update((1).to_bytes(4, "little"))      # 页号 1
assert h.digest() == page1[4032:4096]
```

**不要**用"能不能被 sqlite 打开"当判据：错的密钥也可能打开出一个空库或直接报 malformed。

## 解密

```python
iv = page[-80:-64]
plain = AES.new(key, AES.MODE_CBC, iv).decrypt(page[:-80])
```

- 第 1 页：`page` 取 `文件[16:4096]`，输出 `magic + plain + page[-80:]`
- 其余页：`page` 取整页，输出 `plain + page[-80:]`

保留区那 80 字节原样写回，sqlite 会按 `reserved=80` 解释它们。

## 自测

```powershell
python -m wxlog.sqlcipher
```

它会随机造页 → 用自造密钥加密 → 校验密钥 → 解密 → 逐页比对，验证实现正确性。**没有这个测试就别信任何手写实现。**

## 常见错误

| 症状 | 原因 |
|---|---|
| `database disk image is malformed` | 忘了首页 16 字节盐要换回 magic；或页尾 80 字节保留区被当成有效数据 |
| 解密后能打开但表为空 | 密钥错了，但首页刚好蒙对——补 HMAC 校验 |
| 只有前几页正常 | 页大小不是 4096（少见），或文件尾部有半页 |
| 表能读但内容乱码 | 那是 `compress_content`（zstd 压缩），见 schema.md |