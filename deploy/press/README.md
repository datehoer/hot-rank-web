# HotDay 定时出刊与恢复手册

本轮共 14 期，时间均为北京时间。024 晚刊于 2026 年 12 月 28 日 19:00 开始，之后每天 07:00、19:00 各一期，至 2027 年 1 月 4 日 07:00 的 037 早刊结束。每个时段只允许在起点后的三小时内启动制作。定时器和邮件 Worker 都限制刊期，重启不能补发过期刊物。009 为单独试刊，010–023 为上一轮。

### 026 期起的模型配置

| 步骤 | 运行参数 | 值 |
| --- | --- | --- |
| 分批历史筛查、同事件提名、末篇与资料补查 | `PRESS_CHOOSER` | `gpt-6-luna` |
| 重报及多来源复核 | `PRESS_REVIEWER` | `gpt-6.2-sol` |
| 最终推荐排序 | `PRESS_RANKER` | `gpt-6.2-sol` |
| 选题备用 | `PRESS_CHOOSER_FALLBACK` | `gpt-6-luna` |
| 精编封面、内页与末篇插图 | `PRESS_IMAGE_MODEL` | `gpt-image-2` |

最终排序报错或没有有效编号时，改用不同的备用模型一次。初筛已经使用 Luna，不重复调用相同模型。若最终排序和备用都失败，编排程序按已有规则从合格候选中选择。预算保护触发时停止请求。查看 `issues/026/base/selection.json` 中的 `ranking_model`、`fallbacks` 和 `failures` 可核对本期使用的模型。

精编计划 6 张插图，合计规划 0.36 美元，受原有的 0.39 美元配图规划限额约束。新图单只允许 GPT Image 2，已冻结图单按快照重放。查看 `final/shared/art-budget.json` 核对订单，费用以每期账本为准。详见[单期制作与重放](../../docs/press-run.md)。

## 检查运行情况

服务器程序位于 /opt/hotday-press/app。独立账号 hotdaypress 负责 /var/lib/hotday-press。依赖 Python 3.12、aiohttp、pypdf、PyMySQL、Node 22、Playwright、Chrome、Noto CJK 和 Poppler。不要将任何凭据复制进仓库、成品或日志。

~~~sh
TZ=Asia/Shanghai systemctl list-timers --all hotday-press.timer hotday-mail-status.timer hotday-press-alert.timer
systemctl status hotday-press.service
journalctl -u hotday-press.service -u hotday-mail-log.service -u hotday-mail-status.service --since today
cat /var/lib/hotday-press/trial.csv
cat /var/lib/hotday-press/week.json
~~~

- trial.csv 保留已有历史记录与本轮时段。week.json 只包含 024–037 的耗时、成本、待核账笔数、状态计数与逐期记录。最后一期邮件附发送前的小结，本期的投递结果在后续核对时写回服务器。
- issues/期号 目录下有 PDF、Markdown、实际提交的 EML、逐项指标 metrics.json 和模型账单 requests.json。sources.report.json 记录截稿时间和来源，sources.jsonl 是私有原始材料。
- elapsed_s 含重启等待，active_s 为各阶段的工作耗时之和。mail_seconds 含组装及提交。total_seconds 到提交结束，start_to_delivery_s 到收件服务器确认。mail_bytes 包含附件和 MIME 编码。usd 是已核模型美元费用，pending 是未核笔数，mail_usd 是已验证收件地址的发信费，不包含服务器和采集成本。
- 每美元 500000 个网关额度单位，每期按 3 美元限制。发请求前按核准价表和请求上界预留，在途与待核请求也占额度。图像按单张 0.20 美元预留。网关事后结算，预留不能锁定供应商最终成交价。价格不符时停止。数据库查账只在私有套接字提供，只读且限制令牌、请求编号及返回字段。
- 精编失败时采用最近通过回读验证的版本。邮件只内嵌封面插画，提取不到插画时头条占满整行。简报失败可改用原文导语。没有校验通过的 PDF 则停止。其余新闻宽屏双栏、手机单栏，附纯文本和完整 PDF。

## 投递和核对

- hotday-press.service 读取 /etc/hotday-press 下的 runtime、secrets 和 cloudflare.json，权限 0600。仅使用 Cloudflare 免费方案，发件人为 newsletter@email.hotday.uk。服务器保存单个已验证的收件地址和专用发送密钥。旧 SMTP 凭据不再加载。应用不持有 Workers 部署或分析权限。
- deploy/press/mail-worker.mjs 使用 send_email 绑定 EMAIL，同时指定 destination_address 与 allowed_sender_addresses，和 SENDER、RECIPIENT 保持一致。TRIAL_KEY 是与服务器对应的密钥。GET /health 检查认证，PUT /proof 仅校验，只有 POST /send/期号 在对应开始后五小时内能发信。制作程序仍只在前三小时启动。到期后 Worker 对所有请求返回 404。
- 发信前创建 outbox.lock。accepted 表示 Cloudflare 已接收。delivered 表示对方邮件服务器已接收，无法区分收件箱和垃圾邮件。deferred 表示延迟，deliveryFailed 表示退信，spamRejection 表示被拦截。unconfirmed 表示提交结果不明，先查 Cloudflare Activity log，禁止盲目重发。不要移除防重标记、历史快照、请求账本或图像订单。
- hotday-mail-log.service 通过服务器现有 Wrangler 会话和 /etc/hotday-press/analytics 中的账号标识、命令路径读取 GraphQL emailSendingAdaptive。只保存相关期号、邮件编号、时间和状态到 /var/lib/hotday-mail-log/events.json。若会话失效，恢复 Wrangler 授权后启动 hotday-mail-status.service 核对。回执查询与发信相互独立。
- hotday-mail-status.timer 在各期开始后五小时内的每小时 20、50 分触发，并在 2027 年 1 月 4 日 19:20 最后核对一次。状态服务只核对结果及账本。制作和核对共用 issue.lock。暂停制作可执行 systemctl disable --now hotday-press.timer，保留在途任务和既有结果。

## 部署与验证

从仓库根目录导出已提交的应用。下面的命令只在新建的临时目录安装依赖。需要 Python 3.12、Node 22、Chrome 和 Poppler。可用 `PRESS_CHROMIUM` 指定本机 Chrome。Linux 出刊机还需安装 Noto CJK 字体。macOS 使用本机字体验证同一份中文图表的 PDF 回读，跳过 Linux 字库目录检查。

~~~sh
set -eu
stage=$(mktemp -d)
mkdir "$stage/app"
git archive HEAD hotrank/__init__.py hotrank/detail_sources.py hotrank/press_sources.py \
  hotrank/press skills/hotday-writing deploy/press tests | tar -x -C "$stage/app"
cp "$stage/app/deploy/press/"package*.json "$stage/"
python3.12 -m venv "$stage/.venv"
"$stage/.venv/bin/python" -m pip install -r "$stage/app/deploy/press/requirements.txt"
(cd "$stage" && npm ci --ignore-scripts --no-audit --no-fund)
cd "$stage/app"
if [ "$(uname -s)" = Darwin ]; then
  "$stage/.venv/bin/python" -B -c 'from deploy.press.check_fonts import check_bfrange_restore, check_render_roundtrip
check_bfrange_restore()
print(check_render_roundtrip()["total_pages"])'
else
  "$stage/.venv/bin/python" -B -m deploy.press.check_fonts --render
fi
PYTHONPATH=tests "$stage/.venv/bin/python" -B -m unittest \
  test_press_trial test_press_alerts test_press_ranker test_press_recut test_press_artdesk
node --test tests/test_press_mail_worker.mjs
cd - >/dev/null
~~~

以上测试使用本地模拟邮件和模型。测试完成后可删除临时目录。部署时只复制应用的 hotrank、skills 和 deploy 目录。若要同时测试网站的采集入口，另在开发环境安装仓库根目录的依赖。不要在出刊时段启动制作服务做空跑。

1. 在目标机确认 `hotdaypress` 的主目录是 `/var/lib/hotday-press`，并保留已有 `archive`、`issues`、账本和发件锁。应用放在 `/opt/hotday-press/app`，Python 虚拟环境和 Node 依赖分别在上一级的 `.venv` 和 `node_modules`。在目标路径创建虚拟环境并安装依赖，不搬移临时虚拟环境。核对 Chrome、Poppler 和字体路径。
2. 参考 [runtime.example](runtime.example) 配置 `/etc/hotday-press/runtime`。另行配置 `secrets` 中的 `PRESS_API_KEY` 和 `HOTDAY_WRITE_TOKEN`，`cloudflare.json` 的 `endpoint`、`user`、`recipient` 和 `key`，以及 `analytics` 的 `CF_ACCOUNT_ID` 与 `WRANGLER`。这些主机文件均由 root 保管，权限 0600。部署新版本时保留原有私密配置。
3. 在替换程序前备份原程序和运行配置，确认制作与对账均空闲。核对采集服务、网关、计费服务使用的容器、发布账号、邮件 Worker 和独立运维告警通道。应用目录以外的服务和凭据需要单独恢复。将本目录的 service、socket 和 timer 单元安装到 `/etc/systemd/system`，执行 `systemd-analyze verify` 校验这些单元，再执行 `systemctl daemon-reload`。确认启动预检所需的计费服务、私有回执套接字、邮件凭据及环境变量均可用。
4. 启用前核对下次运行的北京时间和期号。计时器设置了 `Persistent=true`，在有效时段启用可能立即触发工作。确认后执行 `systemctl enable --now hotday-press.timer hotday-mail-status.timer hotday-press-alert.timer`。启动预检会检查价表、回执、邮件配置、字形和日历。回退时恢复同一版程序和运行配置，保留刊期目录及订单。

续期时一起检查 `trial_schedule.py`、`check.py`、`mail-worker.mjs`、`mail_log.py`、`alerts.py` 和三个 timer。同步更新邮件 Worker 上的代码及模拟测试，并用 `systemd-analyze calendar --iterations=15` 逐条校验日历表达式。

## 试运行期间的出刊故障通知

- 从 024 期到 037 期，独立的 hotday-press-alert.timer 在各期开始后五小时内每隔五分钟检查一次，2027 年 1 月 4 日 19:25、19:30、19:35 做最后三次核对。制作服务失败或根本没有启动时，检查仍会运行。
- hotday-press-alert.service 通过 systemd LoadCredential 只读加载 week.json。它以运维账号运行，沿用 /opt/hotday-backup/notify.py 的固定收件人和独立邮件通道。部署前核对运维和刊物收件人一致。出刊程序无需读取运维邮箱配置。邮件只含期号、时间、固定错误类别和说明。
- 自动重试期间暂不报错。制作失败、提交失败或退信在检查到后通知。到点 15 分钟未启动、90 分钟仍未完成或尚未确认送达时也会提醒。回执不明时不得据此重复投递。每期每类故障在邮件服务接受后向 /var/lib/hotday-press-alert 写入去重记录。通知发送失败会在下一轮再试。
- 安装 alerts.py 及同名的 hotday-press-alert.service 和 .timer 后，运行 systemctl daemon-reload 和 systemctl enable --now hotday-press-alert.timer。用 journalctl -u hotday-press-alert.service 核查。单元测试使用模拟发件函数，不向真实邮箱发送测试信。
