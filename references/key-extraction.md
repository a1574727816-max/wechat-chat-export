# 密钥提取：各版本差异与实现细节

微信数据库是 SQLCipher 4 加密的，密钥是**每个库一把 32 字节裸密钥**。难点从来不是解密，是**拿到这把密钥**。

## 版本对照

| 微信版本 | 密钥在内存里的形态 | 取法 | 验证 |
|---|---|---|---|
| 3.x | 明文 key（不同算法） | 内存扫描 | MD5/SHA1 校验 |
| 4.0.x | `x'<64hex>'` 的**明文字符串** | 扫 `x'` 前缀 + 正则 | 首页 HMAC |
| 4.1+ / 4.2 | **没有明文**，只有 `Config.Cipher` 对象里的掩码数据 | 定位对象 + 解掩码 | 首页 HMAC |

实测：微信 **4.2.1.11**，全内存 765MB / 1 亿个 32 字节候选做 AES 暴力匹配，**0 命中**——这证实了密钥不以连续明文形态存在。任何"扫 `x'<64hex>'`"的老工具在这个版本上必然失败。

## 4.1+ 的实现（本项目 Windows 路径）

目标：微信进程里 `com.Tencent.WCDB.Config.Cipher` 这个**类名字符串**是公开的，围绕它找配置对象。

```text
1. 在进程所有可读区扫 "com.Tencent.WCDB.Config.Cipher" 字面量，得到地址集合 A
2. 找引用：在内存里搜 8 字节指针 + 8 字节长度的组合 (addr, 39)
   命中位置 qaddr 是一个 std::string 对象（[ptr][len] 布局）
3. 往回退 0x10 到外层节点 node = qaddr - 0x10
   校验 node[0x10] == ptr 且 node[0x18] == 39（防误命中）
4. config_ptr = node[0x28]
5. obj = read(config_ptr + 0x88, 0x28)
   data_ptr = obj[0x8]   data_len = obj[0x10]   （长度上限 1024）
6. blob = read(data_ptr, data_len)
7. 用固定掩码循环异或解出明文：
   mask = d2c7442458020000004889442450488b450048844c2448488944254048584c24
   plain = bytes(b ^ mask[i % len(mask)] for i, b in enumerate(blob))
8. 在 plain 里正则找 [xX]'([0-9a-fA-F]{64,192})'
   前 64 位 hex = 32 字节密钥；紧接着的 32 位 hex = 该库的 salt
9. 用首页 HMAC 校验（见 sqlcipher.md），通过即采纳
```

同一个进程里通常能找到多个配置对象（每个打开的库一个），所以这一步能一次拿到大部分库的密钥。

实现见 `scripts/vendor/wcdb_key_tool_windows.py`（MIT，原作者 TANGandXUE），`wxlog/extract_key.py` 只是包了一层自动定位账号。

**注意**：掩码和偏移（0x88 / 0x28 / 0x10 / 0x18）是**特定版本逆向出来的**。微信升级后可能失效，失效表现是"找不到 node 或解出来不是 x'...'"。届时按 `pitfalls.md` 的排查表处理。

## 备用路线

### A. 暴力匹配（`wxlog/bruteforce_key.py`）

遍历进程所有可写区，对每个 32 字节窗口做一次 AES-CBC 单块解密，检查解密结果能否与首页第一个密文块配上：

```text
D = AES_dec(K, ct[16:32])
needle = D ^ "SQLite format 3\0"
若 needle 出现在首页 4096 字节里 → 命中（不确定 IV 位置也能用）
```

- 优点：不依赖任何偏移/掩码假设；对 4.0.x 和未来版本都可能有效
- 代价：约 5µs/候选，500MB 内存 8 字节步长 ≈ 7000 万候选，16 进程并行约 1 分钟
- 判定：4.2 上实测 0 命中，说明该版本密钥不在内存里以连续明文存在

### B. 口令 + PBKDF2 派生

新版 SQLCipher 的参数是：`PBKDF2-HMAC-SHA512(passphrase, salt, 256000, 32)` 得到 AES 密钥，每库用自己首页的 16 字节 salt。

难点在拿 `passphrase`——它只在**登录时**算一次：

- Linux：静态分析 ELF 找 WCDB 内部函数，GDB 下断点
- macOS：断在系统 `CCKeyDerivationPBKDF` 上（有公开符号，最省事）
- Windows：可试 `bcrypt!BCryptDeriveKeyPBKDF2`，条件断点 `r8==32`，然后**退出登录重新登录**触发一次计算

拿到后：`enc_key = pbkdf2_hmac('sha512', passphrase, salt, 256000, 32)`，再用 HMAC 校验确认。

这条路要调试器 + 用户重新登录，只在扫描路线全失败时走。

## 失败排查

| 现象 | 原因 | 处理 |
|---|---|---|
| `Weixin.exe is not running` | 微信没启动/没登录 | 让用户登录，确认 `Get-Process Weixin` 有主进程 |
| 打开进程失败 / 读到 0 | 不是管理员 | 提权重开终端（`Start-Process ... -Verb RunAs`） |
| 命中 `x'` 0 个 | 4.1+ 已无明文密钥 | 走 Config.Cipher 路线 |
| 有候选但 HMAC 全失败 | 掩码/偏移不匹配本版本 | 换版本适配，或走暴力匹配 |
| 只拿到一部分库 | 部分库未打开 / 已关闭 | 在微信里点开这些会话再跑一次 |
| `migrate/unspportmsg.db` 拿不到 | 该库不参与常规加密流程 | 忽略，无价值 |

## 凭据与合规

- 只处理**用户本人账号**在本机的数据；不要把工具用在别人电脑/别人账号上。
- 密钥文件（`work/all_keys.json`）等价于数据库密码：不提交、不分享、用完可删。
- 上游项目 `sjzar/chatlog` 于 2025-10 因微信官方函件**整体移除**。公开发布同类工具请自行评估合规风险，并明确"仅用于导出自己的数据"。