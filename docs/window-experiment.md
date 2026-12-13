# 热门话题向量窗口离线实验

此实验只在一次性本地数据库运行，不修改 API 路由、迁移或默认开关。生产代码的 `_SUPPORTED` 仍要求全量索引。直接把部分索引改名或仅打开 `HOTRANK_SEARCH_HALF` 不会启用这里的实验路径。

## 准备样本

1. 在授权的同一时点备份副本上确认 PostgreSQL 16、pgvector 0.8.6、1536 维向量、话题总数和向量空值数。选定 UTC 整数秒 `EPOCH` 和最大行号 `MAX_ID`。使用独立私有目录、`umask 077` 和仅本机用户可进入的 socket 目录。不要把原始数据、指纹或向量提交到 Git。
2. `experiments/window_extract.sql` 是只读提取模板，使用 psql 的 `-XqAt -v ON_ERROR_STOP=1` 和 `-v epoch="$EPOCH" -v after_id=0 -v through_id="$MAX_ID"`。按 ID 区间分批时，每个二进制 COPY 数据流须分别完整导入，不能拼接文件。以主键拒绝重复行。任何中断均回滚对应批次，重取完整批次。向量按 `(hashint8(id) & 7) = 0` 固定抽样，比例约为八分之一。标题只取 SHA-256 的前 128 位，分为原文、NFKC 加小写去空白、再去标点三种口径。归一化统计依赖原库的排序规则，不能据此直接合并话题。
3. 在另一台或另一个本地的**空实验集群**里创建数据库 `hotday_lab` 和角色 `lab`，仅监听私有 Unix socket，`listen_addresses=''`。安装 vector 扩展，在该库内准备以下表。依次使用 `COPY public.cap_data FROM STDIN (FORMAT binary)` 从每个完整流载入。禁止用生产连接运行实验。

   ```sql
   CREATE EXTENSION vector;
   CREATE UNLOGGED TABLE public.cap_data (
       id bigint PRIMARY KEY, source text, first_seen bigint, last_seen bigint,
       valid boolean, heat text, exact bytea, format bytea, simple bytea, embedding vector(1536)
   );
   ```

4. 在隔离库执行 `psql -XqAt -v epoch="$EPOCH" -f experiments/window_counts.sql`。核对总行数、来源数、最大最后出现时间、样本数和各窗口计数。`bad_sample` 必须为 0。输出只有汇总数。`windows` 中的 `returning` 指首次出现早于窗口，但最近上过榜的行，不能据此认定中间有过掉榜。

## 对照

从网站仓库根目录使用已安装项目依赖的 Python 3.12，在刚才的本地实验库运行。实际复核使用 32 个输入、4 个并发连接，禁止同时在该实验库启动两次基准测试。

```sh
python -m experiments.window_bench --socket "$LAB_SOCKET" --port "$LAB_PORT" \
  --init-epoch "$EPOCH" --size 32 --output "$RESULTS"
```

首次运行创建独立的 `window_lab` schema。每种策略单独创建 `trial_ann`，完成后仅移除刚创建的实验索引。若需续跑，不重复指定 `--init-epoch`，用 `--variants days37 days45` 等选择还没完成的组合，输出目录中已有文件不会被覆盖。实验结束后停止临时集群，删除隔离数据和原始提取文件，只保留汇总结果。

- `full` 使用全量全精度 HNSW，`half` 使用全量半精度 HNSW，`days30/37/45` 用固定时间下界的半精度部分索引。全部使用 m=16、ef_construction=64，查询使用 ef_search=800、strict_order、48 个候选及原向量重排。所有方案保留表中的完整向量。
- 每个场景的查询向量是两个合格话题原始向量的均值。使用来源、链接有效性、时间窗和实际热度字段，标题和链接正文被常量替代。输入不含用户搜索词，Top 8 重合率只衡量相对精确查询的结果 ID 重合程度。30 天普通与热度排序使用同组输入。P95 属于小样本尾部观测，包含本地数据库通信和客户端准备，不含模型、鉴权、网络和 Redis。
- `exact` 是现有精确 SQL。`diagnostic` 只在实验会话临时抬高显式排序成本并验证计划，用于观察强制走图时的遗漏。`routed` 允许规划器自行选择，4 个及以下来源或不足 72 小时直走精确查询。未选中图索引、候选少于 48 或达标不足 8 时回退。其耗时包含计划检查。没有模拟生产池超时和网关重试。
- `parallel` 为全来源 30 天、4 个连接、48 次请求，含建连耗时。`writes` 只记录实验表中三批各 100 行的更新，分别测近期话题、仍在窗口外的旧题、重新上榜的旧题的时长，事务回滚，不能代表生产 WAL、其他索引或真实写入负载。
- 可在第二个独立空实验集群运行 `psql -X -v population=339889 -f experiments/window_size.sql`。它以指定规模生成 1536 维半精度向量，专门核对磁盘页占用。不要用这些合成向量评估召回或推断线上速度。

## 单个话题的对照

在相同样本上重新构建一次 37 天实验索引。每种范围独立按固定哈希顺序选取 64 个话题，用自身的完整向量查找相近话题，两条路径均在筛选候选时排除查询 ID。覆盖 30 天全部来源、固定五来源、近 30 天有效话题最多的十五个来源，以及 7 天全部来源。对精确查询无结果的输入单独计数。此测试仍不含用户原始问题。

```sh
python -m experiments.window_holdout --socket "$LAB_SOCKET" --port "$LAB_PORT" \
  --size 64 --output "$RESULTS/holdout.json"
```

## 上线前还需要验证

时间下界在建索引时固定，随时间推移会多保留旧条目。实际滚动需提前构建替代索引、校验覆盖、原子切换并预留两份空间。不要在索引谓词里直接写 `now()`。只有请求的起始时间不早于已验证的索引下界时才允许增加显式下界。旧话题重新上榜必须按 `last_seen` 进入活跃集合。任何超出覆盖范围、回补未完成、计划不符或结果不足的请求应使用完整向量精确查询。测试库里的回滚不会替代线上恢复预案。
