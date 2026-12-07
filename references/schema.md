# 微信 4.x 数据库结构

解密后的目录结构与微信自己的 `db_storage` 一致：

```text
db_storage/
  message/message_0.db      主消息库（最大，通常几百 MB 以内）
  message/message_1.db      较早/分片的消息库
  message/message_2.db      同上
  message/message_fts.db    全文索引（没有 Name2Id，跳过）
  message/media_0.db        媒体索引
  message/message_resource.db
  message/biz_message_0.db  公众号消息
  contact/contact.db        联系人、群、群成员
  session/session.db        会话列表（未读数、最后一条、置顶）
  sns/sns.db                朋友圈
  favorite/favorite.db      收藏
  emoticon/ emotion/ ...    表情、头像等
```

## message_N.db

### 表清单

```sql
Msg_<md5(会话username)>     -- 每个会话一张表
Name2Id(user_name, is_session)  -- rowid <-> 会话/发送者 id
TimeStamp(timestamp)
```

- 会话表名 = `"Msg_" + md5(username)`，username 例如 `wxid_abc...`、`12345@chatroom`、`gh_xxxx`（公众号）、`filehelper`。
- **每个 message_N.db 有自己的 Name2Id**，id 不跨库通用，必须逐库建立映射。
- 反向查表：遍历 `Name2Id`，对每个 `user_name` 算 md5，看 `Msg_<hash>` 是否存在。

### Msg_* 表结构（4.x）

```sql
CREATE TABLE Msg_xxx(
  local_id INTEGER PRIMARY KEY AUTOINCREMENT,
  server_id INTEGER,
  local_type INTEGER,      -- 见下文编码
  sort_seq INTEGER,        -- 毫秒时间，排序用
  real_sender_id INTEGER,  -- -> Name2Id.rowid，群里就是发言人
  create_time INTEGER,     -- unix 秒
  status INTEGER, upload_status INTEGER, download_status INTEGER, server_seq INTEGER,
  origin_source INTEGER,
  source TEXT,             -- <msgsource> XML，可能是 zstd 压缩
  message_content TEXT,    -- 正文
  compress_content TEXT,   -- zstd 压缩的正文（当 message_content 为空时）
  packed_info_data BLOB,
  WCDB_CT_message_content INTEGER,  -- 4 = zstd 压缩
  WCDB_CT_source INTEGER
)
```

### local_type 编码

`local_type` 是 64 位：**低 32 位是类型，高 32 位是子类型**。

```python
t  = local_type & 0xFFFFFFFF
st = local_type >> 32
```

| t | 含义 |
|---|---|
| 1 | 文本 |
| 3 | 图片（XML，含 cdnthumburl/aeskey） |
| 34 | 语音 |
| 43 | 视频 |
| 47 | 表情包 |
| 48 | 位置 |
| 49 | app 消息（XML，含 `<title>`，子类型区分链接/文件/小程序/引用/转发） |
| 10000 / 10002 | 系统消息（入群、撤回等） |

常见 49 子类型：`4`/`5` 链接、`6` 文件、`19` 转发、`57` 引用回复、`2000+` 小程序。

### 内容解码

1. `WCDB_CT_message_content == 4` → `message_content` 是 zstd 压缩的 bytes，要解压。
2. `message_content` 为空 → 看 `compress_content`（同样 zstd）。
3. **群聊文本以 `"<sender_wxid>:\n"` 开头**，要去掉前缀才是纯文本。
4. 49 类型是 XML，抽 `<title>` 当摘要；图片/视频/语音/表情包里没有可分析文本。
5. `source` 列（`<msgsource>`）也是 zstd 压缩，里面是签名、@ 信息等，一般可忽略。

### 发送者与"我"

- `real_sender_id` → `Name2Id.rowid` → `user_name`。
- 私聊里收到的消息 sender 是对面，自己发的是本人 wxid。
- **本人 wxid** 可从账号目录名推断：`wxid_abc123_5cf4` → `wxid_abc123`（末尾 4 位 hex 是实例后缀）。

## contact.db

```sql
contact(id, username, alias, remark, nick_name, ...)   -- 显示名优先级 remark > nick_name > alias
chat_room(id, username, owner, ext_buffer)             -- 群；群名在 contact.nick_name
chatroom_member(room_id, member_id)                    -- room_id/member_id 都指向 contact.id
```

群名一般存在 `contact` 表里该 `群id` 行的 `nick_name`，用户改过名则在 `remark`。

## session.db

```sql
SessionTable(username, type, unread_count, summary, last_timestamp, last_msg_type, ...)
```

`summary` 是会话列表里显示的那句预览，可用作快速核对。

## 其它

- 朋友圈 `sns.db`、收藏 `favorite.db` 结构与消息不同，本工具不处理。
- `biz_message_0.db` 是公众号推送，同理有 `Msg_*` 表，可选择是否纳入分析（一般排除）。

## 时间

- `create_time` 是 **unix 秒**，展示按本地时区（中国 +08:00）。
- `sort_seq` 是毫秒，用于同一秒内排序。
- 统计"活跃天/时段"时记得统一时区，否则深夜分布会整体偏 8 小时。