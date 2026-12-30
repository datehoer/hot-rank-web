# 最新榜单和向量查询的灰度验证

榜单、搜索开关默认关闭。API 启动时不会建表、建索引或改写话题。下面涉及的 SQL 脚本来自同版本的 `hotToday/etl`。先在隔离库核对，避免在磁盘紧张的机器上同时构建两份大索引。

| API 环境变量 | 打开后的变化 | 关闭后的行为 |
| --- | --- | --- |
| `HOTRANK_READ_CURRENT=1` | Redis 未命中时先批量读最新榜单 | 逐来源读原表 |
| `HOTRANK_BOARD_PRIMARY=1` | 统一快照优先，覆盖上一项的设置 | 服从上一项 |
| `HOTRANK_WINDOW_SHADOW=1` | [后台对照](window-shadow.md)，用户仍收精确结果，须关闭半精度直出 | 无后台搜索 |
| `HOTRANK_SEARCH_HALF=1` | 允许大范围请求尝试半精度索引 | 所有请求用原向量精确计算 |

Compose 通过 `hotrank-api.environment` 传入开关。改变容器环境变量需要重新创建 API 容器，单纯重启不会更新配置。应先检查部署机已有的 Compose、环境变量和本地修改，再按现有发布流程操作。

## 统一快照模式

在采集切换前先应用 `primary.sql` 并授予网站账号对 `rank_store.current_board` 与 `rank_store.board_inbox` 的 SELECT 权限。打开 `HOTRANK_BOARD_PRIMARY=1`，核对无缓存下的卡片数、顺序、时间和内容，再打开采集端 `HOT_BOARD_PRIMARY=1`。历史来源表保留作应急回退。

主读批量取每个来源最后成功的榜单，排除未来时间。超过 90 分钟也显示这份榜单及真实采集时间，防止来源停采时退到切换前的旧数据。缺失、异常或解析为空时按时间及行号倒序取统一暂存表最近两条。仍不可用时，只有来源表存在才做最后一次应急读取。无旧表的来源跳过本张卡片，其他榜单继续展示。缓存键和 RSS 保持兼容。

回退前停写，用采集端 `etl.primary rollback` 从切换日起核对并补回缺失的旧表行。确认新旧最新内容、行号、历史及检查点一致后，再关闭主读和主写。直接关闭会让旧榜单再次对外可见。

## 切换前的最新榜单双写

1. 在隔离库执行 `current_board.sql`，确认读取账号对 `rank_store` 有 `USAGE`、对 `rank_store.current_board` 有 `SELECT`，并保留对旧来源表的读取权限。确认来源名由小写字母、数字和下划线组成，最多 63 字符，旧表有 `id`、`insert_time` 和 `data`。
2. 采集端先打开 `HOT_WRITE_CURRENT=1`。等各来源跑完一轮，按采集时间和原始行号核对新旧榜单，再打开读取开关。抽查缓存未命中、命中和到期，核对平台顺序、豆瓣双榜、博客、时间、链接和 RSS。
3. 批读只取数据库当前时间往前 90 分钟内的记录，包含边界。缺失、未来时间、过期、解析失败或整份榜单解析为空时，只重读对应的旧表。批读超过 3 秒或查询出错时，所有来源改走旧表。旧表按采集时间降序，同一秒用较大行号。Redis 的 `rank` 键仍缓存 3600 秒。
4. 回退时先关闭读取，再关闭采集双写。旧缓存可能保留到过期。双写期继续保留旧来源表和最近快照，确保回退有数据可读。

## 向量查询

[近期话题索引的离线实验](window-experiment.md)单独比较全量、30 天、37 天和 45 天窗口。该工具只在独立数据库运行，下面的生产开关仍拒绝部分索引。

- 服务端需要 PostgreSQL 的 `vector` 扩展 ≥ 0.8.0 和独立表 `public.hot_topic_embedding(topic_id, embedding, window_ts)`。其中 `embedding` 为 `vector(1536)`，`topic_id` 对应 `hot_topic.id`。先完成采集端迁移、向量回填和读取授权。只含 `hot_topic.embedding` 的旧库不能使用此分支，关闭半精度开关后精确查询仍依赖独立表。
- 全量半精度索引须建在 `public.hot_topic_embedding` 上。先确认采集端的建索引脚本也已更新，旧版脚本仍指向原表。
- 当前试点只尝试至少 72 小时、超过 4 个不同来源、返回条数在 1 到 48 之间的请求。其余请求直接精确计算。数据库还必须确认索引可用，并在本次过滤条件下自行选择 `idx_hot_topic_embedding_half_hnsw`。计划检查使用 `EXPLAIN`，不执行查询。
- 事务内设置 `ef_search=800`、`iterative_scan=strict_order` 和 `plan_cache_mode=force_custom_plan`。先按来源、时间、有效链接过滤，以半精度余弦距离升序取 48 条，再按完整向量计算相似度，保留严格大于 0.3 的结果。主排序仍为相似度降序，`need_hot` 启用时再按原始 `hot_value` 降序且空值排末尾。
- 扩展或索引不合要求、规划器没选该索引、候选不足 48 条、精排达标数不足或可选步骤异常时，退出该事务后执行原精确查询。近邻搜索即使返回条数足够，也可能漏掉精确查询中的个别话题。
- 上线前按 24 小时、72 小时和 30 天，分别抽查不同来源数量、两种热度排序、前 8 条重合率、返回不足率、P95、写入耗时和磁盘占用。界限需要按实际数据复核。回退到精确查询只需关闭半精度开关。查询向量缓存仍为 1 小时，允许近似搜索的结果键加 `:half-v1`，仍缓存 180 秒。回退后会立即改读原结果键。

## 回归测试

使用 Python 3.12 和 `requirements.txt`。在独立检出中准备仅含本地占位值的测试 `config.py`，可复制 `config.py.example` 并将空白的 `EMAIL["port"]` 填为 `0`。以下测试不需要模型密钥或真实用户数据。

```sh
export NEWAPI_KEY=mock UMAMI_ANALYTICS_ENABLED=false
python -m unittest discover -s tests
```

真实数据库用例默认跳过。另准备一个**一次性的本地 PostgreSQL 实例**，仅提供 Unix socket，使用专用账号 `lab` 和空库 `webtest`。先在此空库中按顺序执行同版本的 `schema.sql`、`current_board.sql`，再在 `public.hot_topic_embedding` 上创建 `idx_hot_topic_embedding_half_hnsw` 半精度余弦索引。以下变量只用于数据库测试。

```sh
export HOTRANK_TEST_PG_SOCKET=/path/to/lab/socket
export HOTRANK_TEST_PG_PORT=56478
python -m unittest discover -s tests -p 'test_rank_postgres.py' -v
```

测试在事务内生成合成数据并回滚。序列值等副作用仍可能保留，测试完应销毁一次性实例。小样本的索引用例只在测试事务内降低显式排序优先级，确保实际覆盖 HNSW 路径。线上代码不会强制选索引。
