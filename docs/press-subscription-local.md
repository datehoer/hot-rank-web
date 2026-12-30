# HotDay 全球早晚刊 · 本地使用手册

从仓库根目录运行 `bash tools/start_demo.sh` 可直接准备并启动本地 Demo。加上 `--stripe-test` 可在同一个管理订阅页测试会员付款，详见[测试会员使用说明](press-stripe-test.md)。

后续已完成一次独立的 Resend 单封试发。参见[试发记录](press-resend.md)。清理沙箱时保留 `.press-local/resend-proof/` 中的防重复投递记录。

首次使用请先按下文安装依赖并初始化样刊。进入仓库，启动后打开 [阅读页](http://127.0.0.1:18775/#live/read)。用 `reader@example.test` 申请订阅，在 [本地收件箱](http://127.0.0.1:18776/) 点确认信，再点网页上的确认按钮。刷新收件箱就能看到赠阅刊物。

```bash
cd /srv/projects/hot-rank-web
.venv-press/bin/python -m hotrank.newsletter serve
```

[管理后台](http://127.0.0.1:18775/admin) 使用自动生成的本机密钥。用本地编辑器打开 `.press-local/runtime/admin.key`，将内容粘贴进登录框。不要把密钥、带个人链接的邮件或数据库放进 Git。退出或刷新后需重新输入。只有本机可访问这些端口。在其他设备开发时需通过自己的安全隧道将同号端口映射到浏览器所在主机。

## 从零安装

在全新检出目录执行。验证环境为 Linux x86-64、Python 3.12、Node 22.23.4、uv、DejaVu Serif 和 Noto CJK。若已有前端依赖，保留现有 node_modules。只在缺失时安装。

```bash
cd /srv/projects/hot-rank-web
test -x .venv-press/bin/python || uv venv --python 3.12 .venv-press
uv pip install --python .venv-press/bin/python -r requirements-press-local.txt
test -x vue-ui/node_modules/.bin/vite || (cd vue-ui && npm ci)
npm install --no-audit --no-fund --prefix .venv-press playwright@1.66.1
export PLAYWRIGHT_BROWSERS_PATH="$PWD/.venv-press/browsers"
.venv-press/bin/playwright install chromium webkit --only-shell
(cd vue-ui && node press-local.mjs)
```

浏览器回归还需要 Playwright 的 Chromium 和 WebKit 系统运行库。当前工作区已在隔离目录准备好。新机器若缺少这些库，可在自己的开发容器里执行 `.venv-press/bin/playwright install-deps chromium webkit`。只启动应用无需装自动化浏览器。本地构建输出在 `.press-local/`，读者页、管理端与测试快照分目录，不发布到 Demo。普通 `node preview.mjs snapshot` 沿用原有只读入口。

## 空库与时间

下面定义的函数只在当前终端有效。新开终端时重新进入项目并定义它。

```bash
cd /srv/projects/hot-rank-web
hotday_press_local() { .venv-press/bin/python -m hotrank.newsletter "$@"; }
hotday_press_local init
hotday_press_local clock 2026-12-17T20:00
hotday_press_local samples
hotday_press_local serve
```

- `init` 创建独立 PostgreSQL 数据目录、newsletter schema、空收件箱和本机密钥。应用仅访问该实例的 Unix 套接字，不读取线上数据库配置或旧 Redis 名单。
- `samples` 从仓库已公开的 013 期抽取实际报道和来源，组合成北京时间周三至周四四份各 8 篇的测试刊物，附本地排印 PDF。一份未通过校验的稿件只留拒绝原因。相同期号不会重复导入。测试刊期、封面日期及部分无图状态用于演练，不能当作正式出版记录。
- 服务默认使用读者与后台端口 18775、收件箱 18776、SMTP 18777。可通过 `--port`、`--inbox`、`--smtp` 调整。在其他终端处理投递时也需指定相同的 `--port`，确保邮件链接指向正确页面。测试邮件都由本地监听器接收。收件箱只供单机开发者使用，任何能访问它的人都能看到测试链接。
- `clock` 查看时间，`clock +12` 推进 12 小时，`clock real` 切回实时时钟。固定时钟下暂停期、链接过期和自动重试都要手动推进。初始时间选在周四晚，下一期就是周五早刊。
- `serve --read-only --snapshot` 用只读 Demo 测试原有入口。仅此回归模式使用扩展的离线热榜样本测试滚动和分页，站内订阅入口关闭。默认开发首页使用带真实原文链接的样刊分组。订阅开关由页面的 `data-newsletter="on"` 控制。原站及线上试刊任务没有接入本地服务。

## 跑一轮真实投递

先用浏览器确认订阅，选择完整版能在本地收件箱查看附件。确认前只有确认信。收件箱首页同时提供 HTML、纯文本及原始 EML。刊物内的个人链接分用途，打开页面不会自动操作。反馈要点提交，退订无需登录或填写原因。只需邮箱即可申请新的管理链接，不能直接查看订阅。

在另一个终端执行以下命令。序号 4、5、6 是样刊索引。发送命令用数据库返回的刊物 ID，以下 ID 适用于刚初始化并导入四期的空库。

```bash
cd /srv/projects/hot-rank-web
hotday_press_local() { .venv-press/bin/python -m hotrank.newsletter "$@"; }
hotday_press_local reconcile
hotday_press_local clock +12
hotday_press_local publish 4
hotday_press_local send 5
hotday_press_local send 5
hotday_press_local reconcile
hotday_press_local clock +12
hotday_press_local publish 5 --large
hotday_press_local send 6
hotday_press_local reconcile
```

第二次发送相同批次应输出 `Queued 0` 和 `Processed 0`。完整版附带 PDF，超过本地编码后 2,000,000 字节上限会改为有效下载链接。轻量版带正文和下载链接，简报版只展示重点。三种形式保留阅读、归档、评价、管理与退订入口。英文界面保留原刊中文稿。

管理后台的“启动批次”按发布时点和当前资格入队，“执行投递”每次最多处理 100 条，手动再次执行会继续剩余任务。可在两步之间暂停、恢复、改偏好或退订，提交前会再检查。07:00 和 19:00 是制刊开始时间，未用于触发发信。只有确认后的首期会自动执行。其余均由本地命令或后台触发。

- `drain` 处理到期任务。明确临时拒绝按 1 分钟、5 分钟退避，最多自动尝试 3 次。未收到结果的任务进入待核对，禁止盲目重试。
- `reconcile` 以本地收件箱实际保存的 Message-ID 核对。状态“服务受理”和“对方接收”分开统计，均不代表阅读。后台的核对按钮只处理选中一期。
- `receipt 3 --state bounced` 模拟投递记录 3 永久退信，记录 ID 见后台。也支持 `complaint`、`received`、`delayed`、`failed`。退信或投诉后停止继续投递。已提交的任务保留历史，乱序、重复回执不能增加接收次数。
- 试发只交给本地 proof@example.test。已明确失败且未受理的任务允许手动重试。单人单期补发要求填写原因，独立记录。正常发刊、首次赠阅、试发与人工补发分别统计。
- `withdraw 5` 撤回本地刊物 5。历史页、单期页和原下载链接将不可用，待发任务取消。

## 接入已定稿文件

使用 `hotday_press_local import /path/to/approved-package`。输入目录只放已批准公开的 `digest.json`、`issue.pdf` 和可选 `cover.jpg`。摘要沿用制刊系统 digest 格式，根字段为 number 字符串、date 北京日期、slot 为 morning 或 evening、version 正整数、validated 必须为 true、items 数组。每篇仅导出 title、section、sentence 和 sources 中的 name、url。不要放试刊邮件、原始 EML、地址、内部备注或未脱敏 PDF。应用验证文件结构、摘要与状态，PDF 的编辑审核仍由制刊方负责。

带 `--private` 可先暂存，再用相同清单公开导入。相同日期及刊次共用身份，内容修改需提高版本。失败定稿留拒绝原因且不会替换已发布刊物。公开版本有独立发布顺序，暂存时的主键不决定投递资格。正式刊物的 PDF 始终按已归档的原始字节下载和附加。

## 测试及清理

```bash
bash tools/check_press_subscription.sh
bash tools/test_press_rank.sh
```

第一个脚本执行后端 lint 和类型检查、前端类型和 lint、普通 Demo 与本地构建、Worker、订阅测试、全部制刊 Python 测试和六组原 Demo 浏览器脚本。浏览器与 SMTP 测试用独立临时目录和回环端口。截图输出在 `.press-local/screens/`，可用 `PRESS_SHOTS` 指定其他目录。第二个脚本额外回归当前热榜工作区，需要相邻的 hotToday 仓库（`demo` 分支使用 `hot_topic.embedding`，`feature/hot-topic-embedding` 分支使用独立向量表）和本机已缓存的 `pgvector/pgvector:0.8.6-pg16-trixie`。容器禁网，只挂载临时套接字目录，测试后删除。

停止服务用 Ctrl+C。以下操作仅用于本地测试，清理前保留仍需要的测试数据。

- 升级从空库执行 `hotday_press_local init`，在事务中应用 `migrations/press_subscription.up.sql`。重复初始化保留本地记录。
- 回滚执行 `hotday_press_local rollback`，在隔离实例上应用 `migrations/press_subscription.down.sql`，删除 newsletter schema、表和索引。收件箱文件仍在。重新执行 `init` 可重建空库。
- `hotday_press_local reset` 会清空该 schema 和本地收件箱并重建空库。会保留本机管理密钥。不要对外部数据库执行本项目的回滚 SQL。
- 若要完整移除开发沙箱，先停掉所有相关进程，确认 `.press-local/runtime/pg/postmaster.pid` 已不存在，再移除不再需要的本地构建目录、`.press-local/runtime` 和 `.venv-press`。保留 `.press-local/resend-proof` 以免丢失已提交标记。它们都已忽略，交付包中不包含本机密钥或邮件。
