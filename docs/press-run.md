# HotDay 早晚刊试运行

先采集一段时间内的新闻，再从同一批资料里选题、写稿、排 PDF。每期单独建一个目录。刊期只接受早刊和晚刊。程序不包含定时器、发信和部署。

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

在运行环境中注入 PRESS_BASE_URL 和 PRESS_API_KEY。前者是包含 /v1 的 HTTPS 网关地址，本机开发可用回环地址。令牌应限制分组、额度和可用模型。不要把令牌放进命令行、稿件、报告或代码。当前文字接口使用支持 JSON Schema 的 Responses API。分组由令牌及网关路由决定，实际渠道以消费日志为准。

~~~sh
python -m hotrank.press "$@" --live --select-only
~~~

没有历史摘要时，这一步只请求一次选题模型。带往期稿件时还会分批比对事件。selection.json 同时记录纯规则目录、模型推荐、校验后的正选和候补。最终排序请求失败时用合格的新稿按规则继续，未获复核的后续报道不入选，错误记入 failures。--rules-only 停用选题模型，仅做链接和规则去重。PRESS_CHOOSER 和 PRESS_BRIEF 默认使用 gpt-6-luna，PRESS_WRITER 默认使用 gpt-6.2-sol。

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

可选 --live --illustrate 会向同一网关的 /images/generations 请求封面及至多两张内页图，需指定 PRESS_IMAGE_MODEL。网关须返回 b64_json 格式的 PNG 或 JPEG。不会跟随远程图片地址。失败时记录错误并用纯文字版。重放这类稿件须同样指定 --illustrate 和原图片模型。第 003 期使用本地插图。实际图片渠道单独记账，费用不包含在第 003 期的文字账单内。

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

工作目录包含原文、模型响应、请求编号和私有校样，保存在仓库之外。对外只需给出通过检查的 PDF。当前运行器按单期工作，不写入线上数据库。正式投递前还需要多天早晚两档对照、真实图片通道核价和投递去重演练。方向及后续验收见[出版方案](press-pipeline.md)。
