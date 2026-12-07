# 微信聊天记录导出与分析（Windows / 微信 4.x）

把自己电脑上微信 4.x 的本地聊天记录，解密成**标准 SQLite**，整理成可查询、可汇总的分析库，并顺手产出说话方式分析。

> 只处理你本人的账号在本机的数据。全程离线，不联网、不写回微信的任何文件。

## 它能给你什么

| 产物 | 说明 |
|---|---|
| `work/wechat.db` | 统一分析库：`message` / `chat` / `person` 三张表 + `v_my_text` 等视图 |
| `exports/my_messages.csv` | 全量消息明细，Excel / pandas 直接读 |
| `reports/style_report.html` | 说话方式报告（句式长度、口头禅、表情、时段、场景差异 + 图表） |
| `exports/chats/*.md` | 每个会话一份可读聊天记录 |

## 环境要求

- Windows 10/11 x64
- 微信 **4.x**（新版 `Weixin.exe`，4.0 / 4.1 / 4.2 都支持）
- Python 3.10+
- 依赖：`pycryptodome`、`zstandard`、`matplotlib`

```powershell
pip install pycryptodome zstandard matplotlib
```

## 快速开始

```powershell
# 0) 微信保持登录状态，然后用管理员身份打开 PowerShell
cd scripts

# 1) 取密钥（需要管理员，只读扫描微信进程内存）
python -m wxlog.extract_key

# 2) 解密所有数据库
python -m wxlog.decrypt

# 3) 合成分析库
python -m wxlog.build_db

# 4) 出报告
python -m wxlog.analyze
```

完成后打开 `reports/style_report.html`。

导可读聊天记录（可选）：

```powershell
python -m wxlog.export_chat --all --min-msgs 200
```

## 原理

微信 4.x 的数据库是 **SQLCipher 4**（AES-256-CBC + HMAC-SHA512，页 4096，页尾 80 字节保留区）。
解密本身不难，难在拿密钥：

- **微信 4.0.x**：密钥以 `x'<64hex>'` 明文常驻进程内存，扫描即可。
- **微信 4.1+ / 4.2**：内存里**没有明文密钥**了，只有 `com.Tencent.WCDB.Config.Cipher`
  配置对象里的掩码数据。需要定位该对象、解掩码，再用每个库首页的 **HMAC-SHA512**
  校验确认——校验通过才算数。

细节见：

- [`references/key-extraction.md`](references/key-extraction.md) —— 各版本密钥存放方式、偏移、失败分支
- [`references/sqlcipher.md`](references/sqlcipher.md) —— 页格式、HMAC 计算、解密流程
- [`references/schema.md`](references/schema.md) —— 微信表结构、`local_type` 编码、内容解码
- [`references/analysis.md`](references/analysis.md) —— 指标定义与 SQL 手册
- [`references/pitfalls.md`](references/pitfalls.md) —— 踩坑记录（建议动手前先看）

## 数据库长这样

```sql
-- 我最常发的句子
SELECT text, count(*) c FROM v_my_text GROUP BY text ORDER BY c DESC LIMIT 30;

-- 我和某人的完整对话
SELECT datetime(ts,'unixepoch','+8 hours') AS t, sender_name, text
FROM message WHERE chat_name='某人' ORDER BY ts;

-- 私聊 vs 群聊：我的平均字数
SELECT c.kind, count(*) 条数, round(avg(length(m.text)),1) 平均字数
FROM v_my_text m JOIN v_chat c ON c.username = m.chat_username
GROUP BY c.kind;
```

字段：`chat_username, chat_name, sender, sender_name, is_self, type, subtype, kind, ts, day, hour, weekday, text`。

## 分析能得到什么

报告里的指标都是可解释的结构特征，不是玄学：

| 指标 | 例子（不同人的量级） |
|---|---|
| 中位消息长度 | 6 字（碎片连发型）/ 25 字（成段表达型） |
| 无标点结尾率 | 60%（还写标点）/ 97%（纯口语） |
| 一次开口平均连发 | 1.2 条 / 4.6 条 |
| 回复延迟中位数 | 8 秒（秒回）/ 4 分钟（间歇看） |
| 私聊 vs 群聊均长差 | 群里更短更随意是普遍现象 |

配合 `references/analysis.md` 里的 SQL，可以继续做按人、按月、按话题的细分。

## 作为 DSH skill 安装

本仓库本身就是一个 skill（`SKILL.md` + `references/` + `scripts/`）。

```powershell
# 复制到你自己的 skills 目录（路径按你的安装调整）
Copy-Item -Recurse . "$env:USERPROFILE\.dsh\skills\wechat-chat-export"
```

之后在支持 skills 的 agent 里，提到"导出微信聊天记录 / 分析我的说话方式"就会命中。

## 增量刷新

拿到新的密钥后（`all_keys.json`），三步即可，不需要管理员：

```powershell
python -m wxlog.decrypt --force
python -m wxlog.build_db
python -m wxlog.analyze
```

或者直接跑 `scripts\refresh.bat`。

## 限制

- 只支持 **Windows**；macOS/Linux 的密钥获取路径不同（macOS 断 `CCKeyDerivationPBKDF` 最省事）。
- `-wal` 里未合并的最新消息不会出现——想最全就先退出微信再解密。
- 微信大版本升级后，密钥存放方式可能再变，`extract_key` 会失效，需要重新适配。
- 图片/语音/视频只统计数量，不做内容解密（那是另一套 DAT/WXGF 格式）。

## 合规与隐私

- 仅供导出**自己账号**的本地数据，用于个人备份与分析。
- 解密后的数据库、CSV、导出的聊天记录都是**明文全量聊天内容**，注意存放位置，
  不要提交到公共仓库或放进会同步的云盘目录。
- 密钥文件（`work/all_keys.json`）等价于数据库密码，用完可以删。
- 上游 `sjzar/chatlog` 已于 2025-10 因微信官方函件移除，同类工具公开发布请自行评估风险。

## 致谢

- 密钥提取：[@TANGandXUE/wcdb-key-tool](https://github.com/TANGandXUE/wcdb-key-tool)（MIT）
- 思路参考：`ylytdeng/wechat-decrypt`、`kkocdko` 的 Linux GDB 断点法、`lopleec/wxchat-export` 的 ELF 分析法

## License

MIT，见 [LICENSE](LICENSE)。第三方代码的归属见 [NOTICE](NOTICE)。