# 实测踩坑记录

按"代价从大到小"排。动手前扫一眼，能省掉几小时的试错。

## 1. 4.1+ 内存里没有明文密钥（最大的坑）

微信 4.2 进程里 `x'` 前缀命中 5000+ 处，但没有一处后面跟 64 位 hex。
继续做全内存暴力匹配（765MB、1 亿个 32 字节候选、16 进程并行 76 秒）也是 0 命中。

**结论**：4.1+ 别再试"扫内存找 hex 密钥"和"AES 暴力匹配"，直接走 `Config.Cipher` 对象路线。
判断版本看 `Weixin.exe` 的 FileVersion。

## 2. 上游 chatlog 项目已因官方函件整体删除

2025-10 之后 `github.com/sjzar/chatlog` 只剩一份说明。网上大量教程仍指向它，
下载会 404，或者拿到的是无法验证的第三方镜像。

**做法**：不要依赖它；本项目用自研解密 + 一个 MIT 的密钥提取实现。

## 3. 页尾 80 字节保留区

SQLCipher 每页尾部 80 字节是 IV(16) + HMAC(64)。如果拿普通 sqlite 建的库去对比，
会以为"解密坏了"——普通库的 `reserved` 是 0，页尾是有效数据。

**做法**：用 HMAC 作为唯一正确性判据；写出来的文件按 `reserved=80` 解读，别再二次加工页尾。

## 4. 用"能打开"判断解密成功是错的

错密钥也可能让 sqlite 打开一个空库，或在 `PRAGMA integrity_check` 才暴露。

**做法**：先 HMAC 校验首页（见 `sqlcipher.md`），通过再写文件。

## 5. 提权：UAC 要用户点

命令行本身没法自己变管理员。可行的自动化：

```powershell
Start-Process -FilePath 'powershell.exe' -Verb RunAs -ArgumentList @('-NoProfile','-File','脚本.ps1')
```

用户点"是"之后子进程才起来。**一定要先把结果落盘**（写日志/写 json），
因为提权的控制台窗口结束后输出就没了。另外别指望 `-Wait` 能拿到 stdout。

## 6. 微信在跑时主库有锁

直接 open 可能拿到 `正由另一进程使用`，也可能偶尔能打开（锁是短时的）。

**做法**：只读读副本；要"最全"就先退出微信再解密（顺便让 `-wal` 合并进主库）。

## 7. `-wal` 里的新消息不会被解密

只读主库时，最近几分钟写进 `-wal` 的消息会缺。

**做法**：交付时说明这点；要完整就先退出微信。别自己去解 WAL（帧格式另算一遍，性价比低）。

## 8. `message_*.db` 里混着非消息库

`message_fts.db`（全文索引）、`message_resource.db` 也匹配 `message_*.db`，
但它们**没有 `Name2Id` 表**，直接查会 `no such table`。

**做法**：按"有没有 Name2Id"过滤，别按文件名过滤。

## 9. Name2Id 是每库独立

`message_0/1/2.db` 各有一份 `Name2Id`，rowid 不通用。

**做法**：逐库建 `rowid -> user_name` 映射，别做成全局缓存。

## 10. 群聊正文带发送者前缀

群里文本存的是 `"wxid_xxx:\n正文"`，不剥掉会污染所有文本统计（长度、词频、高频句全歪）。

**做法**：先按 `real_sender_id` 找到 sender，再剥 `sender + ":\n"` 前缀。

## 11. local_type 不是小整数

`local_type` 是 64 位：低 32 位类型、高 32 位子类型。看到 `25769803825` 不要慌，
它就是 `49 | (6<<32)`（文件消息）。

## 12. `compress_content` 是 zstd

`WCDB_CT_message_content == 4` 或 `message_content` 为空时，正文在 `compress_content` 里，
是 zstd 压缩的 bytes。`source` 列同理。

## 13. Windows 中文控制台的编码

Python 输出中文报 `UnicodeEncodeError: 'gbk' codec`：设 `$env:PYTHONIOENCODING='utf-8'`。

## 14. PowerShell 改文件会写 BOM

`Set-Content -Encoding UTF8`（Windows PowerShell 5.1）会加 BOM。BOM 本身 Python 能跑，
但 `ast.parse` 之类会报 `invalid non-printable character U+FEFF`，部分工具也会出错。

**做法**：改脚本用编辑器/写入工具；批量去 BOM 用
`.NET UTF8Encoding($false)` 重写，或 `Set-Content -Encoding utf8NoBOM`（PS7）。

## 15. venv 建不起来 / pip 不通

沙箱或受限环境下 `python -m venv` 可能卡在 `ensurepip`；pip 也可能连不上 PyPI。

**做法**：先用系统解释器检查依赖是否已存在（`import Crypto, zstandard`），
有就直接用；装包用镜像 `-i https://pypi.tuna.tsinghua.edu.cn/simple`。

## 16. 统计要用中位数，不要用均值

有人在聊天里粘贴过 15000 字的日志，均值立刻被拉高。
"平均每条 11.7 字、中位 6 字"里，中位数才代表真实习惯，均值只用来提示离群值存在。

## 17. 别把数据一起提交

`work/`、`exports/`、`reports/` 里是**明文聊天全量内容**和密钥。
`.gitignore` 必须挡住这些；发布工具时只发代码和文档。

## 18. 交付时的隐私话术

主动告诉用户：

- 解密后的库/CSV 是明文全量，别放进同步盘或公共仓库
- 报告里的抽样语料是真实发言，发布前要自己删
- 密钥文件等价于数据库密码，用完可以删

## 19. 版本升级会再次失效

微信大版本更新后，密钥存放方式、字段结构都可能变。
先跑 `python -m wxlog.sqlcipher`（自测）和阶段 1 的 HMAC 校验，能快速定位是"解密实现坏了"还是"取密钥坏了"。