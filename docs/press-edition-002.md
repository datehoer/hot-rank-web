# 全球晚刊 002 的采集记录

2026 年 12 月 13 日晚，洛杉矶时间。刊期改为早刊、晚刊，取消午刊。早刊可集中处理隔夜发生的事，晚刊用新消息追进展，给重要题目留出分析篇幅。此次只做本地采集与晚刊试印，没有新建定时任务、写入生产库或发邮件。

## 一期杂志用了哪些材料

本期正文共 28 篇，36 个连续编号的正文页。前置的“今夜来电”、封面、两页目录、资料索引和封底另外计，共 42 页。沿用上期的排版方法，稿件及三幅插画重新制作。正文依内容顺序续栏，起始页由排版结果决定。

本期有 58 个不同的外链，其中 46 份来自新接来源，8 份来自 HotDay 已经支持的本地媒体，4 份补充材料为两份 OpenAI 研究仓库文件、一份 Anthropic Institute 调查和一篇美联社报道。按有明确时区的原文时间换算，至少 10 份在洛杉矶 13 日当天发布。当天跟进的媒体报道和较早发布的研究、月度公报及企业文件分开标日期。只有日期的来源沿用原站日期。美国西岸的周日晚间，北京和首尔已经进入周一。

## 首批逐站抽查

表中三列依次表示实际取样链接、可供阅读的详情及本期引用的不同链接。普通报道取可见段落，不能据此声称还原了所有图表、表格和脚注。arXiv 单列摘要类型。标题链接指向实际样本。

| 来源及样本 | 抽查 | 可读 | 采用 | 选择依据 |
|---|---:|---:|---:|---|
| [OpenAI](https://openai.com/index/mazda-openai-automotive-design-astra/) | 4 | 4 | 3 | 发布、价格与合作方实验。区分模型预测、仿真和实测 |
| [Anthropic](https://www.anthropic.com/news/risk-report-updates) | 6 | 6 | 3 | 风险报告和发行公告。企业自评必须注明归属 |
| [Google DeepMind](https://deepmind.google/blog/canos-pst-and-canos-switch-easing-power-grid-congestion/) | 6 | 4 | 1 | 研究条件完整。两条跨到 Google 博客的链接不跟读 |
| [Hugging Face](https://huggingface.co/blog/training-swarms-part-2) | 5 | 5 | 5 | 实验对照和工程记录。机构投稿看实际署名 |
| [arXiv](https://arxiv.org/abs/2612.17333) | 4 | 4 | 4 | 仅采作者摘要，标记 abstract。周日 RSS 为空时用近期论文列表 |
| [TechCrunch](https://techcrunch.com/2026/12/13/claude-users-biggest-request-is-ai-safety/) | 5 | 5 | 5 | 现场体验、采访和及时跟进。传闻注明转述来源 |
| [IEEE Spectrum](https://spectrum.ieee.org/aurora-energy-flexible-data-center) | 4 | 4 | 3 | 适合解释工程细节和本地影响，区分目标与实绩 |
| [世界银行数据博客](https://blogs.worldbank.org/en/opendata/the-tradeoffs-of-small-ai-for-development) | 5 | 5 | 4 | 数据定义、国际比较和价格分析。五月置顶稿未采用 |
| [美联储](https://www.federalreserve.gov/newsevents/pressreleases/bcreg20261210a.htm) | 4 | 3 | 2 | 决议和资本规则优先。两段式短公告未达到正文阈值 |
| [中国国家统计局](https://www.stats.gov.cn/sj/zxfb/202612/t20261214_1966062.html) | 4 | 4 | 4 | 价格与生产统计，只读桌面正文，排除移动端副本 |
| [欧盟统计局](https://ec.europa.eu/eurostat/web/products-eurostat-news/w/ddn-20261211-2) | 4 | 4 | 4 | 跨国就业和农业数据。比较年龄段与调查口径 |
| [德国联邦统计局](https://www.destatis.de/EN/Press/2026/12/PE26_429_611.html) | 5 | 5 | 3 | 贸易、物价、运输，分开发布日期和数据月份 |
| [英国国家统计局](https://www.ons.gov.uk/economy/grossdomesticproductgdp/bulletins/gdpmonthlyestimateuk/october2026) | 3 | 3 | 3 | 发布日历进入正式公报，保留要点和数据修订说明 |
| [澳大利亚统计局](https://www.abs.gov.au/statistics/labour/jobs/multiple-job-holders/sep-2026) | 3 | 3 | 2 | 劳动工时和社会调查，识别关键项目与初次发布日期 |
| 合计 | 62 | 59 | 46 | 55 份正文，4 份预印本摘要 |

首批列名的其他机构也逐一检查过。

- [Ars Technica](https://feeds.arstechnica.com/arstechnica/index) 的订阅源可读，但四个详情页均返回 403，订阅源的前几段不能冒充完整报道。
- [The Verge](https://www.theverge.com/rss/index.xml) 的四个样本中，三个页面的元数据标记为非免费，另一个没有足够证据判断可稳定获取公开全文。只保留线索。
- [IMF](https://www.imf.org/en/news) 在本环境返回的列表停留在九月底及十月初，另看了两篇九月公告和博客入口。只说明本次所取页面时效不合格。
- [OECD](https://www.oecd.org/en/about/news/press-releases/2026/12/oecd-economic-outlook-growth-holds-but-buffers-are-wearing-thin.html) 可查到十二月的报道，但采集客户端访问新闻页、出版页和单篇都收到 403。没有改用搜索摘要填补。
- 各国统计机构是开放类别。本轮也看了美国劳工统计局、加拿大统计局、日本统计局、印度、墨西哥、巴西和南非的统计门户。美国网页和加拿大样本详情返回 403，另几处有专题页、表格和动态入口等情况，未按通用新闻段落接入。这一批不包含这些站点的专用数据接口。

## 在项目中复核

本次新增 14 个来源键，登记在 `hotrank/press_sources.py`，同时进入搜索参数、来源名称、详情解析以及 URL 校验。查询支持来源键不代表数据库已有历史数据。抓取命令只向标准输出写 JSON 行，适合编辑抽查。

```sh
python -m hotrank.services.press --source huggingface --source techcrunch --limit 5
python -m hotrank.services.press --since 2026-12-09 --limit 10
```

- 未指定来源时读取全部十四个入口。`--limit` 限制每站尝试的候选数，实际返回量受可访问性、日期和正文质量影响。可多次传入 `--source`。
- `--since` 按原站日历日期筛选，缺日期的稿件跳过。优先使用带时区的 `article_published_at`，只有日期时保留 `article_date`，订阅时间另存 `feed_published_at`。不要把日期直接拼成半夜零点。59 份中 34 份有明确时区，24 份只有日期，1 份使用订阅时间。
- `article_kind` 标明 article 或 abstract。站点可能只显示机构名，署名应按原页复核。对外部网页内容沿用不可信文本标记和长度上限。源站页面为空、只有标题或出现已知付费提示时不返回文章。
- 固定入口和文章路径分开校验。索引只接固定地址，英国日历只允许特定发布路径。正文跳转仍核对 HTTPS、主机、路径、真实对端及体积。仅 RSS 入口另接收 XML 类型，禁用外部实体解析。
- 本机网络把这些站点解析到了保留地址段。应用对十四个入口均在地址检查时拒绝，未调低保护。实际公开页面由独立 HTTPS 客户端取得，随后在本机按已保存的网页回放。从索引到详情的回放找回全部 59 份有效材料，通用详情入口和 Agent 所用的解析器逐份比对一致。该结果仅验证材料和解析逻辑，不能当作线上网络成功率。原网页和全文未写入仓库。
- 已运行 `python -m pytest -q -rs tests`。122 项通过，6 项因缺隔离 PostgreSQL 或 pgvector 测试环境跳过，另有 3 条已有的 Pydantic 弃用警告。
