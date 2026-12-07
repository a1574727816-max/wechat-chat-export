# 说话方式分析：指标定义与 SQL 手册

分析库 `work/wechat.db` 的核心视图：

| 视图 | 内容 |
|---|---|
| `v_my_text` | 我发出的纯文字（`is_self=1`, `kind='text'`, `type=1`, 非空） |
| `v_all_text` | 所有人的纯文字 |
| `v_chat` | 每个会话的消息数、我的消息数、首末时间 |

字段：`chat_username, chat_name, sender, sender_name, is_self, type, subtype, kind, ts, day, hour, weekday, text`。

## 一、结构指标（比"高频词"更能刻画风格）

| 指标 | 定义 | 怎么读 |
|---|---|---|
| 中位消息长度 | `v_my_text` 里 `length(text)` 的中位数 | 6~12 字 = 碎片化连发型；30+ 字 = 成段表达型 |
| 短消息占比 | `length<=5` 的比例 | >40% 说明大量"嗯/好/是的"式回应 |
| 连发强度 | 同一会话内相邻我的消息间隔 ≤90s 记为一串，统计每串条数 | 平均 4~5 条 = 打字机式；1.2 条 = 一次说完 |
| 回复延迟 | 对方消息后我方第一条的间隔，取中位数 | 10s 内 = 秒回；几分钟 = 间歇查看 |
| 无标点结尾率 | 结尾不在 `。！？…~.；，` 里的比例 | 中文社交里 80%+ 很常见，接近 100% 说明彻底口语化 |
| 问号结尾率 | 真实提问倾向 | 与"祈使/陈述"区分语气 |

## 二、语言特征

- **语气词**：啊/吧/呢/嘛/哈/呀/嗯/哦/诶/啦/呗/咯/嘞…按"每 100 条出现次数"归一化，避免受总量影响。
- **高频整句**：直接 `GROUP BY text`，比分词更能反映口头禅（"明白""还真是""力竭了"这种）。
- **高频片段**：中文没有分词器时用 **n-gram**（2~4 字）近似；记得过滤含 `[` `]` 的表情串和纯标点。
- **网络用语**：词表匹配（yyds / 破防 / 抽象 / 绷 / 麻了…）。
- **表情**：区分三种——内建文字表情 `[捂脸]`、unicode emoji、独立表情包消息（`kind='sticker'`）。三者在语用上完全不同，别混成一个"表情率"。

## 三、场景切分

同一批数据按维度切开对比，风格差异才是最有意思的部分：

```sql
-- 私聊 vs 群聊
SELECT c.kind, count(*), avg(length(m.text))
FROM v_my_text m JOIN v_chat c ON c.username=m.chat_username
GROUP BY c.kind;

-- 对每个人：我的平均长度 / 表情密度 / 提问率
SELECT chat_name, count(*) n, round(avg(length(text)),1) 均长,
       round(1.0*sum(instr(text,'？')>0)/count(*),3) 问句率
FROM v_my_text GROUP BY chat_name HAVING n>50 ORDER BY n DESC;
```

可以得到的结论类型："跟 A 说话平均 15 字，跟 B 只有 8 字"、"在群里几乎不用句号"、"某段时间后开始用'绷'"。

## 四、时间维度

```sql
-- 24 小时分布
SELECT hour, count(*) FROM v_my_text GROUP BY hour ORDER BY hour;

-- 每月消息量与平均长度（看表达习惯漂移）
SELECT substr(day,1,7) m, count(*) n, round(avg(length(text)),1) 均长
FROM v_my_text GROUP BY m ORDER BY m;

-- 深夜占比
SELECT sum(hour BETWEEN 1 AND 3)*1.0/count(*) FROM v_my_text;
```

## 五、常用查询

```sql
-- 我最常发的句子 Top30
SELECT text, count(*) c FROM v_my_text GROUP BY text ORDER BY c DESC LIMIT 30;

-- 包含某关键词的所有发言
SELECT datetime(ts,'unixepoch','+8 hours') t, chat_name, text
FROM v_my_text WHERE text LIKE '%考研%' ORDER BY ts DESC LIMIT 100;

-- 我和某人的完整对话
SELECT datetime(ts,'unixepoch','+8 hours'), sender_name, text, kind
FROM message WHERE chat_name='某人' ORDER BY ts;

-- 我发过的长消息（看是否有成段表达）
SELECT length(text) n, chat_name, text FROM v_my_text ORDER BY n DESC LIMIT 20;

-- 群聊里我只发一个字的情况
SELECT chat_name, text, count(*) FROM v_my_text
WHERE kind='text' AND length(text)=1 GROUP BY chat_name, text ORDER BY 3 DESC LIMIT 20;
```

## 六、导出给 pandas / 其他模型

```python
import sqlite3, pandas as pd
con = sqlite3.connect("work/wechat.db")
df = pd.read_sql("select ts, chat_name, text from v_my_text", con)
df["dt"] = pd.to_datetime(df.ts, unit="s", utc=True).dt.tz_convert("Asia/Shanghai")
```

也可以直接把 `exports/my_messages.csv` 拖进任何 BI 工具。

## 七、还能往哪做

1. **风格画像卡片**：把上面指标压成 8~10 个分数，用于"像不像我"的自动打分。
2. **微调语料**：`v_my_text` 加上下文（前两条对方消息）就是一份"给定对话历史，生成我的回复"的训练集。
3. **情绪/关系分析**：按人统计用词与长度漂移，看关系变化拐点。
4. **时间线回放**：按天重建聊天，做年度总结。

注意：这些分析样本量要够（单个会话 <200 条时统计不稳），结论要写"倾向"而不是"一定"。