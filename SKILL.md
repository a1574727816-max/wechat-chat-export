---
name: wechat-chat-export
description: 当用户要把自己电脑上微信 4.x（新版 Weixin，含 4.0/4.1/4.2）的聊天记录导出成可读、可汇总、可做数据处理的本地数据库，或用这些记录分析说话风格（句式、口头禅、表情、作息、场景差异）时使用。涵盖 Windows 上取 SQLCipher 密钥、解密 db_storage、合成统一分析库、生成分析报告与可读聊天记录。仅限用户本人账号。
---

# 微信 4.x 聊天记录导出与分析

把用户**自己账号**在 Windows 微信 4.x 上的本机聊天记录，解密成标准 SQLite，整理成可查询的分析库，并产出说话方式报告。全程离线，不联网。

## 适用范围（硬性）

| 项 | 要求 |
|---|---|
| 平台 | **Windows 10/11 x64**（macOS/Linux 的密钥获取路径不同，本 skill 不覆盖） |
| 客户端 | 微信 **4.x**（新版 `Weixin.exe`，路径通常在 `C:\Program Files\Tencent\Weixin`） |
| 数据 | `文档\xwechat_files\<wxid>_xxxx\db_storage` 存在 |
| 账号 | **只能是用户本人的账号**。别帮人导出别人的记录 |
| 权限 | 取密钥需要**管理员**；微信必须**已登录并保持运行** |

三项缺一就别硬来，先问清楚：

1. 是自己账号吗？
2. 微信现在是登录状态吗？（不是就让用户先登录）
3. 能点一次 UAC 吗？（取密钥要提权）

## 执行纪律

1. **先只读、后写入**。解密结果一律写进工作目录 `work/`，绝不改动微信原始数据。
2. **密钥与聊天内容不外传**。不上传、不写进日志、不提交到 git、不贴进对话。
3. **每阶段有验收项**，不通过不许进下一步；靠 HMAC 校验判断密钥对不对，不靠猜。
4. 报错就把原始报错读一遍再动手，不要盲目重试同一命令。
5. 数据量大（几十万条）时先跑小样本验证再全量。

## 阶段流程

```
阶段 0  环境探测：版本 / 账号目录 / Python 依赖      → 验收：定位到 db_storage
阶段 1  取密钥（管理员，只读扫内存）                 → 验收：HMAC 校验通过的密钥
阶段 2  批量解密                                      → 验收：解出的库能 sqlite 打开
阶段 3  合成分析库 work/wechat.db                     → 验收：message 表条数 > 0
阶段 4  生成分析报告 + 图表 + CSV                     → 验收：报告里有实际数值
阶段 5  导出可读聊天记录（可选）                      → 验收：md 能正常阅读
阶段 6  交付：文件清单 + 增量刷新方法 + 隐私提醒
```

## 阶段 0：环境探测

```powershell
# 1. 微信版本
(Get-Item 'C:\Program Files\Tencent\Weixin\Weixin.exe').VersionInfo.FileVersion

# 2. 账号目录（可能有多个，取最近修改的）
Get-ChildItem "$env:USERPROFILE\Documents\xwechat_files" -Directory |
  Where-Object { Test-Path (Join-Path $_.FullName 'db_storage') } |
  Select-Object Name, LastWriteTime

# 3. Python 依赖（只需这些，够用就别装别的）
python -c "import Crypto, zstandard, matplotlib, sqlite3; print('deps ok')"
```

依赖缺失时：`pip install pycryptodome zstandard matplotlib`（国内网络可用清华镜像 `-i https://pypi.tuna.tsinghua.edu.cn/simple`）。

脚本自带账号自动探测，也可以显式传 `--account-dir`。

## 阶段 1：取密钥（★必须管理员★）

```powershell
cd <本 skill 的 scripts 目录>
python -m wxlog.extract_key            # 自动找账号，输出 work/all_keys.json
```

原理与分支见 `references/key-extraction.md`，一句话版本：

- **4.0.x**：密钥以 `x'<64hex>'` 明文常驻内存，扫描即可。
- **4.1+**（含 4.2）：内存里已经没有明文密钥，只有 `com.Tencent.WCDB.Config.Cipher` 配置对象里的掩码数据。工具会定位该对象、解掩码、拿到候选 `x'<key><salt>'`，再用每个库第 1 页的 **HMAC-SHA512 校验**确认。

**验收**：`work/all_keys.json` 里的库数与 `db_storage` 下 `.db` 数量接近（个别库如 `migrate/unspportmsg.db` 没有密钥是正常的）。

失败分支（按顺序试）：

| 现象 | 处理 |
|---|---|
| 提示"不是管理员" | 用管理员身份重开终端再来 |
| 一个 key 都没拿到 | 确认微信已登录且在跑；`Get-Process Weixin` 应能看到主进程 |
| 只拿到一部分 | 正常，缺的通常是不重要的库；别为此折腾 |
| 全部失败且版本很新 | 试 `python -m wxlog.bruteforce_key`（暴力匹配），仍不行就照 `references/key-extraction.md` 的断点/口令路线 |

## 阶段 2：解密

```powershell
python -m wxlog.decrypt                # 默认 work/all_keys.json -> work/decrypted
```

逐页 AES-256-CBC 解密，然后把盐值位置换回 `SQLite format 3\0`，得到标准 SQLite 文件。

**验收**：每个库打印"表数=N"且 N>0；`message/message_0.db` 应该是最大的那个。自己可再加一层校验：

```powershell
python -c "import sqlite3;c=sqlite3.connect('work/decrypted/message/message_0.db');print(c.execute('pragma integrity_check').fetchone())"
```

## 阶段 3：合成分析库

```powershell
python -m wxlog.build_db               # -> work/wechat.db
```

把 170 多个 `Msg_<md5(会话id)>` 分散表合成一张 `message` 表，解析类型、发送者、群聊前缀、卡片标题，并生成 `v_chat` / `v_my_text` 视图。表结构见 `references/schema.md`。

**验收**：命令结尾会打印总消息数、"我的文本"条数、时间跨度、会话数。数字要和用户直觉对得上（比如用户说自己主要用一个号，那条数应该集中在少数几个会话）。

## 阶段 4：分析报告

```powershell
python -m wxlog.analyze --db work/wechat.db --out reports --csv exports/my_messages.csv
```

产出 `reports/style_report.html`（浏览器直接看）、`figs/*.png`、`summary.json`、全量 CSV。

指标定义和扩展 SQL 见 `references/analysis.md`。**报告里不要出现用户的真实姓名/群名**——只写数字和统计，抽样语料在交付前问一句能否保留。

## 阶段 5：导出可读聊天记录（可选）

```powershell
python -m wxlog.export_chat --all --min-msgs 200   # 每个会话一份 md
python -m wxlog.export_chat --chat 张三            # 单个会话
```

## 阶段 6：交付

告诉用户：

1. 核心产物路径（`wechat.db` / 报告 / CSV）；
2. 想更完整就先**退出微信**再刷新一次（`-wal` 里可能有最近几分钟的消息）；
3. **隐私提醒**：解密后的库和 CSV 是明文聊天全量内容，别放公共仓库/云盘同步目录；
4. 增量刷新方法：见下。

### 增量刷新

微信重启或升级后密钥**可能变**，所以：拿到新的 `all_keys.json` 后，

```powershell
python -m wxlog.decrypt --force
python -m wxlog.build_db
python -m wxlog.analyze --db work/wechat.db --out reports --csv exports/my_messages.csv
```

也可以直接跑 `scripts/refresh.bat`（不含提权那步）。

## 关键坑（先看再动手）

完整清单在 `references/pitfalls.md`，最贵的四条：

1. **4.1+ 的内存里没有明文密钥**。任何"扫 `x'<64hex>'`"的老工具/老教程在 4.1+ 上必然 0 命中，别浪费几十分钟去验证。
2. **数据库页尾有 80 字节保留区**（IV 16 + HMAC 64）。用 `PRAGMA key` 之类的方式硬解会得到"malformed database"，因为普通 sqlite 建库的 reserved 是 0。
3. **解密后一定要跑 HMAC 校验**，不要用"能不能打开"当判据——错误的密钥也可能让 sqlite 打开一个空库。
4. **别在微信运行中去 open 主库做写操作**，会占用锁；只读拷贝、并且优先读 `work/` 里的副本。

## 提问清单（不要省）

1. 阶段 1 前：确认是自己账号、微信已登录、可以点 UAC。
2. 阶段 3 后：如果统计结果和用户直觉差很多，问一句"你是不是还有另一个微信号"。
3. 阶段 5 前：抽样语料要不要保留（里面是真实聊天内容）。
4. 交付时：是否需要按人/按时间的细分分析。

## 参考

| 文件 | 内容 |
|---|---|
| `references/key-extraction.md` | 各版本密钥存放方式、算法细节、断点/口令路线、失败排查 |
| `references/sqlcipher.md` | SQLCipher 4 页格式、HMAC 计算、解密流程 |
| `references/schema.md` | 微信 4.x 表结构、local_type 编码、内容解码规则 |
| `references/analysis.md` | 说话方式指标定义、SQL 手册、扩展方向 |
| `references/pitfalls.md` | 实测踩坑记录 |