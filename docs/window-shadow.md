# 30 天窗口索引的后台对照

默认关闭。启用后，用户照常收到完整向量精确查询的结果。API 只在部分精确查询完成并写入原有缓存后，另借一个空闲数据库连接做对照。后台结果不会返回给用户，也不会写入 Redis。这个开关不会创建、切换或删除任何索引。

## 试验范围与开关

先在隔离数据库按同版本 `hotToday/etl/window_index.sql` 和 `window_index.py` 准备已激活的部分索引。API 账号需要对 `public.hot_topic` 和 `public.hot_topic_embedding` 的 SELECT 权限、`rank_store` 的 USAGE 和 `rank_store.window_index` 的 SELECT。要求 pgvector ≥ 0.8.0 安装在 public。保持 [全量半精度检索](rank-reads.md) 的 `HOTRANK_SEARCH_HALF=0`，避免改变用户看到的结果。

| API 环境变量 | 默认值 | 作用 |
| --- | --- | --- |
| `HOTRANK_WINDOW_SHADOW` | `0` | 仅 `1` 启用后台对照 |
| `HOTRANK_WINDOW_SHADOW_SAMPLE_RATE` | `0.01` | 对符合条件的请求随机抽取 1%，允许大于 0 且不超过 0.05 |
| `HOTRANK_WINDOW_SHADOW_MAX_INFLIGHT` | `1` | 每个 API 进程同时最多运行 1 或 2 个对照任务 |

配置无效时跳过对照。只有结果缓存未命中、走精确查询、时间跨度为 720 小时、来源集合与本次已授权的全部来源相同、请求前 8 条时才会抽样。已有的全量半精度检索路径不参与对照。没有精确结果时只记一次计数。任务满时直接跳过，连接池空闲连接少于 2 个时同样跳过。多进程部署时按进程数核算总并发。

后台只读事务限时 2 秒，借连接限时 100 毫秒，锁等待限时 50 毫秒，单条数据库语句限时 1250 毫秒。关闭服务时在关闭连接池前取消并回收任务。停用时把开关改回 `0`，按现有部署方式重新创建 API 容器使新环境生效。无需清缓存或删除索引。

## 如何防止少查一段时间

抽样时，精确 SQL 同时返回实际计算的起始秒和表 OID。这两项内部字段不进入响应或缓存。后台参数直接使用同一个起始秒，跨午夜也不重新取当前时间。注册表的截止秒只用于核验覆盖范围，不会拼入查询。

1. 对照任务检查是否恰有一条活跃记录，校验表和索引的 schema、名称、OID、字段类型、索引状态、半精度表达式、余弦算子类和部分索引的完整谓词。索引截止秒必须小于或等于精确查询起始秒。
2. 用本次参数生成自定义计划，通过 `EXPLAIN` 核对规划器是否选择了指定的 `public.hot_topic_embedding` 窗口索引。索引按 `window_ts` 过滤，实际时间范围仍由话题表的 `last_seen` 决定。保留来源和非空链接过滤，按半精度距离取 48 条，再按完整向量相似度严格大于 0.3 过滤和重排。平分时沿用原来的热度排序选项。
3. 再次读取注册表和系统目录。若活跃行版本、索引或有效性变化，丢弃本次质量统计。前后台使用不同事务，期间新增或更新的话题仍可能造成结果差异。

## 读日志

每个抽中的请求产生一条 `window_shadow` 汇总日志，只有固定原因码、数量、时长和质量指标。应用不会在该日志中写入查询、向量、来源、结果 ID、标题、链接、用户标识、执行计划或异常文本。

- `reason=ok` 表示取够 48 个候选和 8 个通过筛选的结果。分别统计 `short_candidates`、`short_results`，评估召回时也应纳入这些有质量指标的样本。精确结果为空时只记录 `empty_reference`。
- `top1` 表示首条相同，`same_order` 表示整个 ID 序列相同。按布尔值为真的比例汇总。`overlap_at_8` 是相同 ID 数除以精确结果数，后者不足 8 时以实际条数为准。`reference_count` 和 `shadow_count` 分别是精确与后台的返回条数。
- `exact_ms` 与 `shadow_query_ms` 只计各自的查询耗时。`shadow_ms` 还包括取还连接、目录检查和执行计划检查。对同一组成功样本按字段分别取第 95 百分位，同时报告样本量和超时占比。它们不代表用户请求的端到端延迟。
- `missing_registry`、`inactive`、`invalid_index`、`uncovered`、`other_plan`、`rotation` 分别表示缺表、没有活跃索引、索引不符、时间不覆盖、计划未采用、运行期间切换。`busy`、`pool_busy`、`timeout`、`cancelled`、`schedule_error`、`error` 表示资源不足、中止或执行异常。单独统计这些原因的占比，无需再发起一次精确查询。

## 本地回归

使用 [隔离测试库和 Python 环境](rank-reads.md) 运行以下命令。未设置测试 socket 时跳过数据库用例。数据库用例只使用本地 Unix socket、空白 `webtest` 测试库和 `lab` 角色，要求服务器关闭 TCP 监听。合成数据与测试索引在事务内回滚。

```sh
python -m unittest discover -s tests -p 'test_window_shadow.py' -v
python -m unittest discover -s tests -p 'test_rank*.py' -v
```
