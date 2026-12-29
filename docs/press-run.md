# HotDay 早晚刊试运行

先采集一段时间内的新闻，再从同一批资料里选题、写稿、排 PDF。每期单独建一个目录。刊期只接受早刊和晚刊。本页介绍单期制作和重放。服务器的自动出刊、预算、投递、回执与告警见[定时出刊手册](../deploy/press/README.md)。

## 给早晚刊加插图和最后一页

新刊用 `--magazine` 开启下文的编辑流程和四项更新。只想复印旧刊时，沿用建档时的开关、候选限制、模型和历史刊期。新版使用独立的快照版本，不能混入旧刊目录。

- 在通过跨期检查的落选稿和当期全量资料里回查原始文件、数据及回应。已确认的新进展也能补查。匹配只产生线索，复核须有独立信息和原文依据。不得把同稿转载算成第二个消息源。
- 保留原始时刻与判定依据。巴西通讯社须先核对页面、订阅和抓取时刻，冲突未解决时保留待核标记。联合国新闻订阅的正午占位只作日期，DeepMind 的发现时刻与文章时间分开保存。
- 检查写给编辑的说明和多余转折。资料缺项通常仅提醒，必要的归属、样本限制和当事人的原话保留。直接混入正文的写稿指令进入返修。
- 在常规新闻之外额外找最多 20 条生活或人文素材，总候选上限 240。合适的篇目进入「最后一页」，占原定篇数中的一篇。没有合适题材时不编故事。手工编排时可用 `edit.closing` 指定 `order` 最后一项的整数编号。

图片仍需显式开启。沿用下文的 `archive`、`work` 和 `cutoff`，在新目录中运行以下命令。第二条命令才会收费。第三条只尝试用本地缓存复印。每期最多请求一张封面、两张内页图。出图失败时查 `run/artwork.json` 和 `run/report.json`，排版通过不保证三张图都已返回。

~~~sh
export PRESS_IMAGE_MODEL=gpt-image-2
set -- --magazine --archive "$archive" --input "$work/sources.jsonl" \
  --output "$work/run" --cutoff "$cutoff" --slot morning --number 008
python -m hotrank.press "$@"
python -m hotrank.press "$@" --live --illustrate
python -m hotrank.press "$@" --replay --illustrate
~~~

## 用指定模型做一期主编版

`python -m hotrank.press.chief` 从已经验收的自动版开始。它复用自动版的采集、筛选、证据和记者稿。之后的选题、改稿、美术和看样均由程序调用指定模型完成，运行时无须打开 Codex。它只在本地交付 PDF 和核验记录，没有发送、定时或发布步骤。

将 `--base` 指向用 `--magazine` 出刊并已通过检查的自动版目录，`--input` 指向当时同一份 JSONL。必须保留自动版的快照、筛选、校对、来源及有用到的历史材料。封面需要合适的长稿，末篇需要有出处的故事。没有合格材料时会停下。排版依赖与自动版相同，查看图文校样还需 Poppler 的 `pdftoppm`。

~~~sh
set -- --base "$work/run" --input "$work/sources.jsonl" \
  --newsroom "$work/shared-drafts" --output "$work/C1-Sol/run" \
  --editor gpt-6.2-sol --variant 'C1 · Sol' --max-calls 22
python -m hotrank.press.chief "$@" --live --plan-only
python -m hotrank.press.chief "$@" --live
python -m hotrank.press.chief "$@" --replay
~~~

前两条命令允许付费，第一条只向主编索取目录，完整出刊会复用目录。省略 `--live` 时只读已有模型回复，缓存缺失即停止。重放需要原版相同的字体、Chromium、Poppler 和排版版本，三张校样的任一像素改变都会产生新的看样请求。输出目录、自动版目录和补稿目录须彼此独立。做横向比较时可共用 `--newsroom`，每版改用新的 `--output`、`--editor` 和 `--variant`。同一缓存目录应由一个进程写入，多个版本依次运行可直接复用补稿。

| 环节 | 由谁完成 | 范围和检查 |
| --- | --- | --- |
| 选题与栏目 | `--editor` 或 `PRESS_EDITOR_IN_CHIEF` | 读入围标题、媒体和时间标签。保留原篇数，至多换入 5 篇且不超过总篇数的四分之一。记录补位、重复编号和被淘汰的稿件 |
| 补写和查重 | `--routine` 默认 gpt-6-luna，长稿或复杂稿交给 `--writer` 默认 gpt-6.2-sol，历史复核由 `--chooser` 默认 models/gemini-3.8-flash 完成 | 只补新选入的稿。程序回查原始资料，排除已被拒绝的配对。供补充用的数据表和同媒体材料不能单独当作独立印证 |
| 全刊审读 | 同一主编模型 | 看到每篇标题和各段前 42 字，可给最多 12 篇普通稿改题或删段。封面、末篇和可选的一篇多来源稿另读编号原文及初稿，提供完整新稿，核对引用、数字和图表。若校验不通过，按 `--rounds` 决定是否再改，默认每篇最多两轮，用尽后保留底稿并记录原因 |
| 插画 | 主编提出构图，`--image-model` 默认 gpt-image-2 负责绘制 | 按最终选定的三篇原始资料核实题材，分别生成封面、正文中段和末篇插画。图片缺失会停下。要省略绘图可在新目录第一次运行时设置 `--no-art` |
| 终审 | 排版器、程序和同一主编模型 | 程序回读全刊文字、链接、图表和页码，主编查看封面、中段和末篇三张实际页面截图，给出意见。看样不会直接改动正文。设置 `--no-visual` 可略过截图和模型看样，保留排版及机器检查 |

每次执行的 `--max-calls` 限制新请求数，覆盖文字和图片，默认 22 次。它不限制金额。模型或网关报错会中止，不自动换模型。再次显式加 `--live` 会补齐未缓存的请求，若上次响应不完整，仍可能被网关收费。对完成的每次执行，`calls/` 记录新请求及可用的请求编号和用量。单价随网关计费方案变化，请按实际账单核算。

- `edition.pdf` 是排印样刊，`issue.json` 保留带出处的正文。只在本次运行成功且 `report.json` 的 `status` 为 `verified` 时使用。查看 `need_review` 和 `proof.json` 再决定是否发布。机械核验通过也可能有文字、事实或版面问题。
- `plan.json` 是篇目排序、替换及栏目。`editor.json` 区分模型提案、实际采用、正文是否变化、保留底稿原因和补稿记者。`checks.json` 记录逐篇校对，`artwork.json` 保存画面和生成信息。看样意见只涉及提供的三张图。
- `responses/` 与补稿目录保存可复印的模型回复。含原始新闻材料和请求信息的工作目录应留作本地审核，分享时单独复制成品。

## 让同一位主编选图、删稿并重编末篇

用 `hotrank.press.recut` 从已验收的 C 版定稿继续制作。程序从 C 版快照读取主编型号，无需人在对话中改稿。新刊若直接做精编版，可以在前一步制作 C 版时加 `--no-art --no-visual`，避免重复购买旧版三张图。已经出过的 C 版直接复用，保留原目录。

~~~sh
set -- --base "$work/C1-Sol/run" --output "$work/sol-recut" \
  --image-budget 0.45 --pictures 6 --target-chars 18500 --max-drop 6 --control
python -m hotrank.press.recut "$@" --live
python -m hotrank.press.recut "$@" --replay
~~~

- 默认生成 D2 精编版。加 `--control` 同时生成 D1，全刊按原顺序保留 C 版标题、段落、图表及出处。两版共用一次绘图订单，每版单独排印、看样。输出目录须与 C 版分开。首次运行加 `--live` 才允许新付费请求，省略时只读回复缓存。保持选项和排版环境一致即可重放。
- 新建 D2 用六步流程重写末篇，详见下节。可在 `shared/narrative.json` 查看每条提案、编评、最终选择、提纲、核实和试读意见。若未能通过，整刊沿用 C 版末篇，标记待复核。
- 主编按各篇内容和可用额度决定图位、模型与构图。保留封面、原内页图位及末篇，余下的图放在主编选出的文章开头。末篇改写后，再审一次能供两个版本共用的末图。每张图按模型预留金额。默认每期绘图预算 0.45 美元，最多 6 张，`--pictures` 可设 3 至 9。预算不足时先减图位，无法覆盖必选位置就停止。所有图的预留之和须在限额内才会下单。默认值下，可供六图计划选择的 GPT Image 2、Banana 2.1 和 Banana Pro Preview 现分别预留 0.06、0.065 和 0.14 美元。008 试验时沿用原预留表 0.04、0.065 和 0.16 美元。
- 金额限制针对**下单预估**。网关按实际用量收费，可能波动，未提供锁定成交价的接口。预算不含文字主编与看样。查看 `shared/finalart.json` 和 `shared/art-budget.json` 核对构图、订单及预留。对同一期复用同一输出目录，换目录会另开一份预算。下单后中断且没有收到可用回复时，程序拒绝重购该张，先核实网关账单并找回原响应。默认 `--max-calls 26` 同时限制本次文字与图像新请求总数。
- 主编通读全稿，最多两轮提出撤稿与删段。默认目标约 18,500 个非空白正文字符，允许 18,000 至 19,300，最多撤 6 篇。封面、末篇、多来源稿不参加普通删改，配图稿不能撤。程序会拦截可能删掉限定、拆开引语、损失图表依据等建议。保留证据比凑足删稿数重要。篇幅不达标时会在 `D2/run/report.json` 标记待复核。真实页数以排版结果为准。查看 `shared/condense.json` 对照每项删改及拒绝原因。
- 交付前看每版的 `run/report.json`、`run/proof.json` 和根目录 PDF。排版器回读目录、段落、出处与图表，并核对篇首图和首段同页。主编每次看至多三张实际 PDF 页，覆盖所有配图页。若设置 `--no-visual`，只执行排版和程序核验。程序不改线上定时任务，不投递。

### 只试写最后一页

从已验收的 C 版提取末篇的来源包。六步由同一模型分开请求，写作模型看不到旧稿。换模型时另用一个输出目录。示例只重放缓存，首次运行允许付费时加 `--live`。

~~~sh
python -m hotrank.press.recut --base "$C_RUN" --output "$STORY_RUN" \
    --story-only --story-editor kimi-k3.1-pro --max-calls 12
~~~

1. 在编号原文里找三到五个切入点，各附一小段可以逐字核对的原文。
2. 逐个说明看点和可删的细节，再从提案中选一条，写明理由。
3. 决定手法、开头、转折和结尾，标明依据。
4. 写一篇 300 至 550 字的故事，按段给出来源编号。提纲提供方向，不要求照抄句子。
5. 对照原文检查标题与各段，逐处说明事实问题和改文。程序复查编号、长度、出处和数字。若修正后篇幅仍不合格，把问题交回写作步骤，再核一次。
6. 试读只看标题和正文，复述故事，指出亮点和弱点，决定保留或返修。返修要重新写、核对和试读。

单独试写不调用绘图、排版和全刊审读。通过后输出 `closing.json` 和 `narrative.json`。内容校验默认每步至多两次，写作到试读最多两轮。未通过的试写将 `closing.json` 记为 `null` 并以非零状态退出。网关失败和预算用尽会中断，不自动补买。再次运行复用已有的合格响应，`--max-calls` 限制本次进程的新请求数。相同模型的试读和事实编辑都可能漏错，刊发前仍应核对原文中的称谓、时间和因果。

### 读者校样与旧刊重放

新建的杂志版和模型主编版在 `issue.json` 记录 `"typography": "compact"`。正文左对齐，中英文之间加空格，逗号、分号转半角并在后面留空格。排版器保留中文句号、引号、问号和数字中的千分位，只在排印时转换。跨栏时优先让单词和数字整体移动，短尾段与出处尽量放在同一栏。缺少该字段的旧刊保留原样式，方便按原校样重放。

末篇按快照中的 `story_style` 重放。无标记和版本 2 均保留各自的旧流程，版本 3 使用六步流程。遇到民调，先看各项回答能否重叠、分母是否相同，区分受访者的判断与实测发生率。缺少问卷或报道依据时不声称是多选题。

## 分开设置初筛、复核和最终排序模型

加 `--newsroom` 试跑这套分工。默认从最多 180 条候选中选 32 篇，另留 12 篇候补。可以分别用 `--limit`、`--count` 和 `--reserves` 调整。不加这个开关时仍用原有的 GPT 配置和 120、30、10 的篇数设置。两个模式都要显式加 `--live` 才会访问模型并可能计费。

下例适用于已经配置 hotToday 和模型网关的机器。先按下文配置 `HOTDAY_API_URL`、`HOTDAY_WRITE_TOKEN`、`PRESS_BASE_URL` 和 `PRESS_API_KEY`。采集使用现有资料，截稿时间取自本次快照。归档根目录可以是空目录，也可以含往期的 `*/run/issue.json` 和验收报告。制作下一期时另建目录，递增期号，晚刊用 `--slot evening`。

~~~sh
set -e
export PRESS_CHOOSER=gpt-6-luna PRESS_RANKER=gpt-6.2-sol
export PRESS_REVIEWER=gpt-6.2-sol PRESS_CHOOSER_FALLBACK=gpt-6-luna
export PRESS_ROUTINE=gpt-6.2-sol PRESS_BRIEF=gpt-6-luna
archive="$HOME/HotDay"
work="$archive/008-morning"
mkdir -p "$work"
python -m hotrank.press.collect --mode cached --limit 25 --include-datasets \
  --output "$work/sources.jsonl"
cutoff=$(python -c 'import json,sys; print(json.load(open(sys.argv[1]))["cutoff"])' "$work/sources.report.json")
set -- --newsroom --archive "$archive" --input "$work/sources.jsonl" \
  --output "$work/run" --cutoff "$cutoff" --slot morning --number 008
python -m hotrank.press "$@"
python -m hotrank.press "$@" --live
python -m hotrank.press.briefing --run "$work/run" --live --repair --repair-model gpt-6.2-sol
~~~

第一条编排命令只做规则初选。第二条生成 `run/edition.pdf`，也可以先加 `--select-only` 查看选题。第三条只读取验收通过的定稿，每 8 篇一批，每篇写一句话并附所据段号和文章来源。程序检查条数、顺序、段号、用词和数字。加 `--repair` 后，每批最多再请求一次，只处理有问题的句子。简报保存在 `run/briefing/index.md` 和 `run/briefing/digest.json`，不改动 PDF。

| 工作 | 环境变量 | 从 026 期起的服务器配置 |
| --- | --- | --- |
| 跨期初筛、同一事件提名、末篇和补充资料筛查 | `PRESS_CHOOSER` | `gpt-6-luna` |
| 最终推荐 44 篇并排序 | `PRESS_RANKER` | `gpt-6.2-sol` |
| 最终排序报错或没有有效推荐时的备用模型 | `PRESS_CHOOSER_FALLBACK` | `gpt-6-luna` |
| 复核疑似重报、第二份材料及其引文 | `PRESS_REVIEWER` | `gpt-6.2-sol` |
| 头条、长原文、多来源、有表格、后续进展和作者稿 | `PRESS_WRITER` | `gpt-6.2-sol` |
| 常规稿、短稿 | `PRESS_ROUTINE` | `gpt-6.2-sol` |
| 一句话简报 | `PRESS_BRIEF` | `gpt-6-luna` |

定时制作和命令行的 `--newsroom`、`--magazine` 都支持 `PRESS_RANKER`。未设置或留空时，最终排序仍沿用 `PRESS_CHOOSER`。命令行在上述任一模式下未设 `PRESS_CHOOSER` 时沿用原默认值 `models/gemini-3.8-flash`。已有快照应使用原配置重放。若 Gemini 使用单独的网关，请同时配置 `PRESS_GEMINI_BASE_URL` 和 `PRESS_GEMINI_API_KEY`。

选题请求最多改用一次不同的备用模型，备用留空或与主模型相同时不切换。复核仍按原有规则独立执行。定时制作中所有调用共用每期 3 美元额度，触及预算保护时不会改用备用模型绕过限制。显式指定排序模型时，`snapshot.json` 的 `ranker` 记录配置，`selection.json` 的 `ranking_model` 记录实际采用的模型，未采用模型排序时为 `null`。可用 `fallbacks` 和 `failures` 核对回退与失败原因。

选题卡把媒体所在地和事件发生地分开。发表时间以原文为先，缺失时用订阅时间。两者相差至少一小时、发表晚于抓取都会标出，只有日期的材料单列。已知在截稿时刻或之后发表的稿件，以及截稿后才抓到的版本，均不参与选题。论文按实际读到的版本标出预印本或作者接收稿，另留期刊入口。

`report.json` 顶层的 `timing` 统计全部候选的时间异常，`quality.time_review` 只列出最终采用且时间待核的主稿。可以用稿件编号回查 `candidates.json` 里的原始时间。一个稿件可能有多个提醒。

自动选题后再回查同一份 JSONL 中初选池之外的材料，最多提名 25 对。复核通过的材料写入 `supplements.json`，逐对决定见 `selection.json` 的 `research`。人工指定 `--edit` 或使用 `--rules-only` 会跳过自动配对和回查。数据表只供相关稿件核对口径，当前匹配 BLS、巴西央行、MLPerf 和 METR。没有原表、只有索引或没有新增事实时不附加。是否实际引用以成稿为准。

重放时保留同一份输入、往期顺序、运行目录、模型配置和参数，跳过采集。以下两条命令只读已有模型响应，缺少对应缓存会停止。重放会重新写出成品，留存原件时请先复制运行目录。

~~~sh
python -m hotrank.press "$@" --replay
python -m hotrank.press.briefing --run "$work/run" --replay
~~~

## 通过 hotToday 采集并冻结本期资料

同机部署可使用[可选的 Compose 叠加文件](../docker-compose.collector.yml)。初始化数据库、只启动指定来源、开启整点采集和回退的步骤见同级仓库 `hotToday/docs/content-service.md`。原有的 `docker-compose.yml` 单独启动时不启用这套服务。

网站进程和采集命令都可以读取环境变量 `HOTDAY_API_URL`、`HOTDAY_WRITE_TOKEN`。前者填写服务根地址，例如 `http://127.0.0.1:7547`，路径 `/internal/v1` 由客户端加上。跨机器连接使用 HTTPS。令牌由运行环境注入，勿写入命令参数、刊物目录和代码。客户端不读取代理环境变量，不跟随重定向。

两个变量都没有设置时，保留原来的本机采集方式。只设置一项、鉴权失败或内部服务出错时，客户端报错退出，不会再逐站发请求。已有的 `--input` 离线编排和 `--replay` 模型响应重放仍可独立使用。

同机部署时，采集密钥放在本仓库的 `.env.scraper.local`，文件权限设为 `600`。Compose 只给 `hottoday-worker` 加载该文件，更新密钥后需重新创建这个容器。

- `HOTDAY_BLS_API_KEY` 供 `bls_data` 一次批量查询 CPI-U、失业率和非农就业总量。未配置时分别匿名查询。通过内容服务的 `/internal/v1/datasets?sources=bls_data` 读取数据。新闻稿、RSS 和网络诊断都不使用该密钥。
- `HOTDAY_CF_SCRAPER_KEY` 供 Dawn 商业和 Science 新闻的备用读取服务使用。去掉该配置即可停用备用服务。网站、本机旧版采集命令和网络诊断均不会调用它。可用 `--source dawn --source science_news --limit 1 --scope collection` 小范围检查两家来源。

~~~sh
export HOTDAY_API_URL=http://127.0.0.1:7547
work="$HOME/HotDay/006-evening"
mkdir -p "$work"
python -m hotrank.press.collect --output "$work/sources.jsonl" --limit 25
~~~

默认提交 `press_global` 任务，使用已启用的杂志来源。采集器复用最近 900 秒内的可用结果，等待其余任务完成，再按洛杉矶时间确定截稿点。快照纳入指定窗口内本次涉及的来源已有的正文和论文摘要。旧刊的本地文件不会混入本次导出。导出会核对行数、来源和内容类型，完整收到后再替换本地 JSONL。没有可用行时命令以非零状态结束，并保留原来的文件。

| 选项 | 用途 |
| --- | --- |
| `--mode if_stale`、`--max-age-seconds 900` | 复用未过期结果，其余来源排队采集 |
| `--mode cached` | 只查已有结果，不发起新的来源抓取 |
| `--include-datasets` | 让支持该参数的 hotToday 快照同时导出数据表。重新下载这类快照时，给 `--snapshot-id` 命令也加上此开关 |
| `--mode force` | 要求刷新，服务仍可合并同时到达的相同任务 |
| `--scope collection` | 限于本次任务关联的版本。失败来源如有上次成功结果，则按服务的回退规则处理 |
| `--source deepmind --source unnews` | 只选指定来源。可重复使用 `--source` |
| `--boards-only`、`--feeds-only`、`--feed bbc_africa` | 分别选有详情的热榜、订阅组、指定栏目。订阅栏目可以重复指定，快照按栏目过滤 |

采集报告 `sources.report.json` 提供 `snapshot_id`、`collection_id`、`cutoff` 及各来源状态和错误。判断当次是否抓到新稿时，需查看 `collection_status` 和各来源的 `state`、`origin`。即使本次部分来源失败，窗口内也可能仍有这些来源的早先版本。`dataset` 和 `lead` 不进普通选稿池。连续更新页用真实原址加 `event_key` 区分每条事件，已刊引用也保留该编号。

使用 hotToday 服务时，Ars AI 的批量刷新只读公开订阅，Nature 和印度快报仅将确认免费的文章写入正文。仅有标题或订阅摘要的条目保留为 `lead`，可在采集中心或 `/internal/v1/articles?sources=ars_ai&content_status=lead` 查看。这类条目不会进入刊物的正文快照。重试、逐次网络记录、24 小时及 7 天成功率由 hotToday 提供。未配置内部服务时的本机采集命令保留原有联网方式。

收到某一期的快照编号后，可重新下载同一批资料。下面的操作只读取冻结快照。不会触发采集或重新计算截止时间。

~~~sh
snapshot=$(python -c 'import json,sys;print(json.load(open(sys.argv[1]))["snapshot_id"])' "$work/sources.report.json")
python -m hotrank.press.collect --snapshot-id "$snapshot" --output "$work/replayed.jsonl"
cmp "$work/sources.jsonl" "$work/replayed.jsonl"
~~~

接入后，已有机构和热榜的详情解析会先校验来源和地址，再向服务请求该文章，允许复用 24 小时内的结果。只有匹配原地址或经过校验的跳转入口的正文、摘要会返回调用方。访问受限、仅有线索和无匹配结果都不会把订阅摘要当作正文。

## 多来源组稿与采集检查

采集接入顺序、资料格式和同批对照结果见[来源清单说明](press-source-handoff.md)与[36 项接入表](press-source-backlog.csv)。

新运行目录会标记 event_packets。自动选题将已通过跨期筛查的新稿交给选题模型找同一事件。研究摘要、尚待确认的更新和被跨期复核重新放回的条目不能经此途径取得补充材料资格。模型先给双方引文，程序只接受出自实际候选标题或导语的片段。再每五组一批，截取每份资料开头最多 4,500 字符，核实具体事件和新增信息。只将确认有增量的材料放进资料包。文字高度重合、同一个原始来源或只有转述的材料不重复入选。漏判、请求失败和材料不足的情况会留下记录，不能据此宣称已获独立证实。

一个资料包最多四份。selection.json 的 companions 记录配对判断，packets 和 reserve_packets 对应正选和候补。资料包内原文按顺序连续编号，最多每份 18,000 字符。稿件实际来源仍从正文引用回填。report.json 的 quality.multiple_offered 统计有补充材料的成稿，multiple_cited 才统计实际引用多份材料的成稿。两个数都不能自动等同于独立查证。手工选题清单和 --rules-only 不调用自动配对。跨期筛查和画图分别最多三路并发，--workers 1 可串行运行。

写稿提示里的 number_groups 只提供同一来源、同一单位的数字及原段号。进入 PDF 前仍要核对每一行。自动修订通过 title、changes、caption 中对应的字段提交改动，只能修改已指出问题的位置。保留其余段落和数据，再对整稿复核。复核历史刊物时，若存在完全匹配的旧版全文修订缓存，将读取旧响应。

对已出刊的工作目录可以离线导出来源诊断表。下例需要 sources.jsonl、sources.report.json 和同一截稿时刻的 run 目录。新版在 run/previous_urls.json 保留去重链接，旧样刊可读工作目录中的 history.json。输出须为新的 CSV 文件，以免覆盖已有记录。

~~~sh
python -m hotrank.press.coverage --issue "$HOME/HotDay/005-morning" \
  --output "$HOME/HotDay/005-morning/source-coverage.csv"
~~~

## 第 005 期起的选题和排印

每次出版传入最近几期定稿。第 005 期带入第 002、003、004 期的 94 篇稿件。旧版文本刊物可将标题、导语、来源转换成与新版一致的文章列表。导语放在 paragraphs 的第一项，链接放在 sources 各项的 url。仅有 URL 清单时仍能排除原链接，无法识别另一家媒体写的同一件事。

~~~sh
work="$HOME/HotDay/005-morning"
mkdir -p "$work"
python -m hotrank.press.collect --output "$work/sources.jsonl" --limit 25
cutoff=$(python -c 'import json,sys; print(json.load(open(sys.argv[1]))["cutoff"])' "$work/sources.report.json")
python -m hotrank.press --input "$work/sources.jsonl" --output "$work/run" \
  --cutoff "$cutoff" --slot morning --number 005 --limit 180 --count 32 --reserves 12 \
  --previous "$HOME/HotDay/002-evening/run/issue.json" \
  --previous "$HOME/HotDay/003-morning/run/issue.json" \
  --previous "$HOME/HotDay/004-morning/run/issue.json" \
  --workers 4 --live --illustrate
~~~

早晚刊放在同一根目录时，可用 --archive "$HOME/HotDay" 替换全部 --previous 参数。程序按日期和期号倒序读入三个更早的 */run/issue.json，只使用同目录 report.json 状态为 verified 的定稿。未出刊、未通过验收和不早于本期期号的目录跳过。首次运行空目录可以不传历史。旧版试刊没有验收报告时用 --previous 明确指定。两种传法选其一。

示例会调用收费模型。需事先设置文末说明的网关和图片模型。每篇近期稿件取标题和开头 135 字，连同期号、顺序、日期交给选题模型。先按链接排除已刊原文，再以 40 条为一组核对剩余候选，包括可能补位的稿件。模型同时标记事件涉及的地区和国家，不能根据媒体所在地直接推断。

| 结果 | 后续处理 |
| --- | --- |
| 独立事件 new | 参加本期排序。再次对照已刊目录并检查同一期的重复版本 |
| 疑似同一事件 repeat | 取该稿与命中的那篇旧稿，隐去初判理由后再比对。只在确认属于独立事件、两边都找到原句、最终主编模型仍主动推荐时恢复。其余不进正选和候补 |
| 实质进展 update | 必须指出旧稿、说明新变化并摘出能在新标题或导语中逐字找到的原句。第二次选题仍确认有重要进展才保留，写作先交代变化 |
| 漏判、编号重复、依据无效、批次请求失败 | 对应稿件不参与补位。全部未通过时停止。已付费的成功响应留在本期目录 |

history.json 保留往期摘要，screening.json 可逐条复核前后两期的关系。selection.json 中的 rules 保留未经过模型筛选的离线对照结果，实际付印顺序看 packets 和 issue.json。已刊摘要或候选变化需新开目录。原链接如被原站改写，仍按用过的 URL 排除。模型也可能遗漏标题与导语之外的更新。

逐对复核在第 005 期出刊后加入。新刊期的 snapshot.json 使用 pair_review 标记，避免旧刊重放时追加未缓存的推理。该期初筛标出了 7 条疑似重复。把这 7 对交给模型单独比对时，它将国际油价下跌和韩美投资项目识别为两个事件。第 005 期保留首次出刊结果，没有回填或重写。reconsidered 记录重新参与排序的候选，不保证最终入选。

为避免同一市场占据大半本杂志，选题先保留头条，再给不同地区留位置。初始上限为每个地区 28%、每个国家及每家媒体各 18%，按篇数向上取整。供稿不足时允许放宽。跨地区稿件单列，未能识别的稿件不算覆盖了一个地区。最终分布按实收稿统计。

目录根据标题实际行高分配条目，保留跨页长稿。正文图表使用可搜索文字和矢量图形。写稿模型提出两到五行可比数字，每行给出原文段号。程序逐行对照来源、数值、单位和明确相邻的年份。图表保留原单位。只有符合特定句式的并列病例数和票数能共用单位。任一行不合格就省去整张图，保留合格正文。三个以上连续年份可用折线，两年两项完整数据可排成对照表。summary.json 的 toc 各项通过 chart_page 标记图表所在正文页。数值命中不能证明统计口径或行名一定正确。

report.json 的 quality 以最终保留的稿件为准，统计候选和入选的来源、分类、单来源稿件数，以及有图表提案的篇数、初检通过数、最终采用数和数据行数。checks.json 里每篇的 chart_initial 和 chart_final 记录逐行的处理结果。若整篇被撤下，初检仍留在 checks.json。成刊页码和入选数以排印通过后的 summary.json 为准。

中文版标题或正文残留韩语字母时，按阻断问题处理。自动校样回到原文修订一次，仍有残留就用候补。图题与行名另行检查。对有过错误的专名，另用[公司名表](../skills/hotday-writing/references/companies.json)记录原文、官网、正式拼写和可能的错误拼法。名称有歧义时还要求匹配业务背景。未收录的拼写仍可能出错。

## 第 003 期试刊

2026 年 12 月 14 日早刊，洛杉矶时间 01:54:36 截稿。窗口从 12 月 7 日开始，主要用来挑选还没写过、有足够细节的报道。各篇原文日期保留采集记录中的日期，可能与读者所在时区相差一天。

| 环节 | 本期实测 |
| --- | --- |
| 输入 | 19 家来源的 155 条材料。主动采集 92 条，热榜补采 63 条。德国 heise 有 15 条链接，未取到合格正文 |
| 初选 | 剔除上期已用链接、重复稿，限制纯摘要后，得到 107 条候选 |
| 推荐 | Luna 挑出 44 条，程序排出 32 篇正选。与纯规则的 32 篇重合 11 篇 |
| 编辑 | 沿用 23 篇正选，补入 7 篇推荐池里的稿件和 2 篇规则池里的稿件。德国工业产出和订单合为一篇 |
| 成品 | 32 篇，14 家来源，33 个不同原文地址，5 张插图。221 段正文含 22,178 个汉字，共 27,952 个非空白字符。正文 32 页，整本 36 页 |
| 核对 | 全部 33 次文字模型调用在 New API 找到了对应的消费记录，均走 OpenAI-kisger。人工核对了稿件与所附资料，并调整了标题、措辞、时态和归因 |

| 用途 | 模型 | 调用数 | 网关计费（美元） |
| --- | --- | ---: | ---: |
| 比较 107 条候选 | gpt-6-luna | 1 | 0.002888 |
| 短稿 | gpt-6-luna | 3 | 0.001922 |
| 其他文章 | gpt-6.2-sol | 29 | 0.450146 |
| 合计 | | 33 | 0.454956 |

网关记录合计输入 168,389、输出 28,026 个 token。账单只反映文字模型的网关扣费，不含供货折扣、绘图、机器与人工。试刊插画由 ImageGen 另行生成后在校样清单中指定。按同样用量每月 60 期约 27.30 美元，篇数、资料长度和模型价格都会影响费用。

选题的主要差别在于时间和材料深度。规则最初同时收进同一条韩股快讯的三个版本，还选了一张收盘价表。现在排稿时会合并同日韩联社滚动更新，只保留最新版，并过滤这类报价表。Luna 把研究报告排得更靠前，却漏掉了豆包手机功能调整和韩国暖冬对服装店的影响。编辑保留了这两篇，并把送餐机器人从推荐第八位调到封面。一次试刊无法证明某一种排法长期更好。

## 环境

在仓库根目录运行，建议使用 Python 3.12。采集沿用仓库的 aiohttp、beautifulsoup4、lxml 和系统时区资料。准备稿件用 Python 标准库和仓库内的 [HotDay 中文编辑标准](../skills/hotday-writing/SKILL.md)。排版另需 Node.js、Playwright、Chromium、中文字体和 pypdf。仓库应用服务不必安装排印组件。Codex 桌面已有相应依赖时会尝试自动查找，其他机器可以单独准备出版环境。

~~~sh
python -m venv .venv-press
. .venv-press/bin/activate
python -m pip install aiohttp beautifulsoup4 lxml pypdf
npm install --prefix "$HOME/.local/share/hotday-print" playwright
export NODE_PATH="$HOME/.local/share/hotday-print/node_modules"
"$HOME/.local/share/hotday-print/node_modules/.bin/playwright" install chromium
~~~

Linux 机器还需要系统提供可用的中文字体，例如思源宋体和思源黑体。可用 PRESS_CHROMIUM 指定现有浏览器的可执行文件路径。替换字体或浏览器版本后，分页可能改变，打印后会再读一遍整份 PDF。

## 分步运行

以下命令给出一次早刊的示例。为统一去重和截稿时区，用同一个目录中的抓取报告确定实际截稿时间。只在采集成功后继续编排。首次运行没有上期时省略 --previous。次日或晚刊改用新的工作目录、期号和 morning 或 evening。

~~~sh
set -e
work="$HOME/HotDay/003-morning"
mkdir -p "$work"
python -m hotrank.press.collect --output "$work/sources.jsonl" --limit 18
cutoff=$(python -c 'import json,sys; print(json.load(open(sys.argv[1]))["cutoff"])' "$work/sources.report.json")
set -- --input "$work/sources.jsonl" --output "$work/run" --number 003 \
  --slot morning --cutoff "$cutoff" --count 32 --reserves 12
python -m hotrank.press "$@"
~~~

采集默认回看七天，每源或每个订阅栏目默认尝试 12 条，可用 --limit 增至 25 条。--boards-only 单独采热榜，--feeds-only 单独采海外订阅，--feed 可重复指定栏目，例如 --feed bbc_africa --feed guardian_technology。新增 13 家媒体、29 个栏目，逐篇获取正文。每站的失败计数保存在报告里。全部失败时，采集以非零状态退出，已有的 JSONL 不会被清空。--previous 可重复传入近几期 issue.json 或原文 URL 数组。

最后一条命令只运行规则，写出 snapshot.json、candidates.json 和 rules.json。候选池上限默认为 120。排序先看日期、信息量和出处，也为来源较少的稿件留位置。目标按篇数分配，科技约 55%，商业经济约 30%，其他约 15%。缺稿会放宽比例。编号只在本期候选池内有效。

### 只比较选题

在运行环境中注入 PRESS_BASE_URL 和 PRESS_API_KEY。前者是包含 /v1 的 HTTPS 网关地址，本机开发可用回环地址。令牌应限制分组、额度和可用模型。不要把令牌放进命令行、稿件、报告或代码。GPT 使用流式 Responses API，Gemini 使用非流式 Chat Completions。两条路径均要求符合 JSON Schema 的完整响应。分组由令牌及网关路由决定，实际渠道以消费日志为准。

~~~sh
python -m hotrank.press "$@" --live --select-only
~~~

选题可能包含排序、同一事件的配对复核，以及带往期稿件时的分批比对。selection.json 同时记录纯规则目录、模型推荐、校验后的正选和候补。最终排序和可用的备用模型均失败时用合格的新稿按规则继续，未获复核的后续报道不入选，错误记入 failures。--rules-only 停用选题模型，仅做链接和规则去重。未启用 --newsroom 或 --magazine 时，PRESS_CHOOSER 和 PRESS_BRIEF 默认使用 gpt-6-luna，PRESS_WRITER 默认使用 gpt-6.2-sol。

### 写稿、排版与重放

~~~sh
python -m hotrank.press "$@" --live --draft-only
python -m hotrank.press "$@" --live
python -m hotrank.press "$@" --replay
~~~

第一条生成 draft.json，可在这里停下校样。第二条读取同一目录的响应缓存，按需写候补并生成 edition.pdf。也可以从离线初选直接进入第二条。第三条禁止访问模型，缺少缓存就会停止。第一次提出请求后若连接中断，服务端可能已计费，程序不会在同一次运行中循环重试。再次使用 --live 前核对失败请求。同一工作目录只运行一个出版进程。

每篇可取一到四份资料，每份最多取开头 18,000 个字符。每个非空原文段落按顺序编号，稿件的 refs 指向该资料包的段落号。每篇的 packet 保存候选编号。程序检查引用编号和来源是否存在，来源链接由程序从采集快照回填。编号有效不能证明所有表述都准确。尤其要看预定日期是否已过、统计口径是否一致、当事方的说法有没有写成已核实事实。

单篇写作失败会按顺序补入候补。正文实排少于 20 页时继续写尚未用过的候补，候补耗尽则停止。无页数上限。验收检查段落、页码、书签、目录跳转和 PDF 中的原文地址。排版失败或页数不足会保留已通过检查的旧版。report.json 的 verified 表示通过上述机械检查。外链是否仍在线及读者能否读满半小时要另行验证。

### 自动校样和候补

自第 004 期起，程序把带时区的截稿时刻和原站发布时间交给写作模型。所有初稿先检查段落编号，再用仓库内的 [校样脚本](../skills/hotday-writing/scripts/check_prose.py) 按最终阅读次序复核。检查器读标题、正文、稿件实际引用的原文段落和上一篇的开头。写稿仍可并行，校样决策按目录顺序执行。

| 发现 | 程序如何处理 |
| --- | --- |
| 预告日期已经过去仍写“将于”、不可能的日期、同段既说没有罢工通知又断言罢工推迟、部分韩文经营状态冲突 | 自动请原写作模型核对一次。修订后仍有这类冲突，弃稿并依次尝试候补 |
| 统计口径、引用里没有相应小数百分比、对当事人说法的归因、相邻日期式导语、重复结尾等疑点 | 回查原资料并最多修订一次。先比较明确冲突数量，再比较其余需修订项。只有风险减少时才使用修订稿，保留未解决的提示 |
| 可能刻意的转折等文风提示 | 只记录，不因此付费改稿 |
| 标题压缩到难读、文末评论材料缺什么、图题和图注时段冲突 | 检查对应位置，保留未命中段落和引用。修图题不得改变数据，也不能只删图注来掩盖时段冲突 |
| 金额与所引资料冲突 | 按原文单位精确换算。明显数量级错误、标题与导语直接冲突等会阻断刊用，修辞改进不能抵消金额问题。明确的近似值单独提示 |

检查器不会替换词语或凭空补证据。只有日期的预告在当日不会按过期处理。省略年份或缺少时区时仍可能误判。对于明确传入的人工定稿，程序只列提示，不自动改写。没有提供 --edit 的运行会在 report.json 中标注 has_editorial_input 为 false，checks.json 可追溯每一篇的初检、复检和采用结果。机器验收通过不表示新闻事实均已独立证实。只有在规则、提示词、程序和输入完全相同的情况下才能按原请求离线重放。旧版 issue.json 仍然可以独立排印。

复核已经生成的文章无需模型或联网。

~~~sh
python skills/hotday-writing/scripts/check_prose.py "$work/run/issue.json" \
  --candidates "$work/run/candidates.json"
~~~

### 在独立目录复核已刊内容

保留原刊 run 目录，包括 responses、issue.json、candidates.json、snapshot.json 和配图。默认只诊断，不请求模型。老刊被拒的图表可从原稿响应匹配，标题、段落和引用编号都必须一致。存在歧义时停止。

~~~sh
python -m hotrank.press.audit --source "$work/run" --output "$work/inspect"
~~~

需要校样时先在新的独立目录运行一次 --live，会向网关发送命中问题的稿件和原文，产生费用。之后使用同一目录的 --replay 只读模型缓存重新排版。两种模式都会在校样目录生成 proof.pdf、issue.json、summary.json 和审计记录。不要把校样当成下一期的去重历史。

~~~sh
python -m hotrank.press.audit --source "$work/run" --output "$work/review" --live
python -m hotrank.press.audit --source "$work/run" --output "$work/review" --replay
~~~

参见[第 005 期复盘](press-audit-005.md)。调整选题规则后，原刊的候选和提示词可能已不相同。复核原刊请用 audit 命令，新一轮选题另建目录。

### 插图与人工校样

从第 026 期起，服务器定时制作设置 `PRESS_IMAGE_MODEL=gpt-image-2`。精编只向美术编辑提供这一个型号，封面、内页和末篇合计计划 6 张。每张按 0.06 美元规划，共 0.36 美元，仍受配图规划额度 0.39 美元和整期 3 美元预算约束。规划金额与实际扣费分开记录。已经冻结的图单继续按原快照重放。核对新刊可查看 `final/shared/snapshot.json` 中的 `recut.image_model` 和 `final/shared/art-budget.json` 中的 `orders`。

自动版可用 `--live --illustrate` 请求封面及至多两张内页图，须指定 `PRESS_IMAGE_MODEL`。一般图片模型走 `/images/generations`，网关须返回 `b64_json`。第 003 期使用本地插图，实际图片渠道单独记账。

以下三个 Banana 型号在 008 期复测时使用 `/chat/completions`。客户端按完整型号选择接口，同时请求图片与文字，读取回复中内嵌的单张 PNG 或 JPEG。它们沿用 Gemini 的网关与密钥设置。

- `models/gemini-nano-banana-2.1`
- `models/gemini-nano-banana-3`
- `models/nano-banana-pro-preview`

自动版可设置 `export PRESS_IMAGE_MODEL=models/gemini-nano-banana-2.1`。模型主编版在首次出刊时设置 `--image-model models/gemini-nano-banana-2.1`，换型号须使用独立输出目录。重放保持原选项和型号。两种接口都不会下载回复中的远程图片链接，失败时也不会自动换接口再次付费。自动版在 `artwork.json` 记录失败项，模型主编版要求三张图齐全才继续排印。

--edit 接受一个 JSON 文件。candidates 必须从本期 snapshot.json 原样复制，防止给别的刊期套用旧编号。order 为主稿顺序，also 给主稿增加辅助来源。sections、images 和 replace 的键用主稿编号。插图用相对于工作目录的路径。下面是格式示意，省略的字段沿用程序结果。

~~~json
{
  "candidates": "从 snapshot.json 复制完整哈希值",
  "order": [42, 87, 12],
  "also": {"87": [92]},
  "sections": {"42": "科技与工程"},
  "cover": "salad.png",
  "images": {"12": "court.png"}
}
~~~

如需修正文稿，在 replace 中以编号为键放入完整的 title 和 paragraphs。每个段落用 text 和 refs 两个字段。可以在原请求已缓存时带 --edit 文件和 --replay 修改内容。若新选了题、增减资料或改变了提示词，需要先用 --live 补齐新的请求。改过正文后须重新核对证据。

只想把一份已有定稿重排时可独立运行排版命令。这个命令也适合小样，不要求满 20 页。

~~~sh
python -m hotrank.press.layout --issue "$work/run/issue.json" --output "$work/proof/edition.pdf"
python -m unittest discover -s tests -p 'test_press*.py'
~~~

## 运行边界

工作目录包含原文、模型响应、请求编号和私有校样，保存在仓库之外。单期命令不负责投递。定时任务使用独立的刊期目录、账本、发件锁和邮件回执，按[定时出刊手册](../deploy/press/README.md)操作。设计背景见[出版方案](press-pipeline.md)。
