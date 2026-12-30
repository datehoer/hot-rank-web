# HotDay · Resend 单封试发与后续接入

**指定测试邮箱已收到 1 封样刊。** 这次通过 Resend 的单封邮件接口发送，没有导入联系人，没有发布群发任务。发件地址为 `newsletter@email.hotday.uk`。提交时间是北京时间 2026 年 12 月 30 日 00:04。收件箱中的主题包含“HotDay 全球晚刊 · 测试样刊 013”。测试未开通订阅。

## 验证结果

| 检查 | 结果 |
| --- | --- |
| 发送前 | 密钥能读取发信域名、分组和回调列表。域名 verified，区域 us-east-1。收件箱身份和指定测试地址匹配。 |
| 提交 | 一个收件人，一个请求。服务商返回邮件 ID，随后查询到 delivered。 |
| 收件箱 | 独立读取目标邮箱原始 MIME，核对唯一标记、完整主题、发件地址和收件地址。 |
| 正文 | HTML 和纯文本版本均包含 8 个预期新闻标题，附有测试提示。仅含原文等有效链接。 |
| 附件 | JPEG 封面、12,452 字节 PDF 与生成文件逐字节一致。PDF 可解析，共 8 页。 |
| 发信认证 | 接收服务器的 Authentication-Results 显示 SPF、DKIM、DMARC 均为 pass。 |

这只证明本次邮件在该测试邮箱中的接收情况。没有验证 Gmail、QQ、163 或 Outlook，也未测量群发送达率。真实邮件用单封 API 发送。群发、自动导入和签名回调使用隔离环境验证，未接到线上任务。

## 隔离与操作

- 单封适配器 `hotrank/newsletter/resend.py` 使用单收件人白名单。禁止抄送和密送，拒绝本机链接。API 请求只访问 Resend，关闭重定向与自动重试。每封使用独立幂等键。
- 本机授权使用的 Resend 密钥在仓库外的 `~/.config/hotday-press/resend.key`，文件权限 0600。应用不会自动把它用于本地收件箱或试刊。用过的临时邮箱凭证已移除。交付包不含凭证、测试地址、个人链接、原始邮件或数据库。
- 本次试发入口为 `hotrank.newsletter.proof`。首次提交前会独占创建开始标记，再记录服务商 ID。不确定时只核对，已提交时重复调用只查状态。保留 `.press-local/resend-proof/`，不要按早期本地手册直接删除整个 `.press-local`。单封试发记录与普通订阅队列分开，避免管理后台统计混入测试信。
- 在恢复外部使用前，建议轮换出现在聊天中的密钥并撤销这次的临时邮箱凭证。此轮没有修改服务商密钥、账户配置、DNS、Cloudflare Worker、定时器或生产数据库。

## 本地验证

本轮 409 项 pytest 通过，其中 53 项订阅测试包含 18 项新增 Resend 测试，另有 1 项 Demo、327 项制刊、28 项热榜。独立 Node Worker 测试另计 1 项。类型、lint 和前端构建通过。现有依赖仍有弃用和浏览器数据更新提示。本地测试库重复应用迁移后数量不变，4 期样刊、0 用户、0 投递记录。

安装依赖后，下列命令只执行本地测试，不会访问真实 Resend 或邮箱。

```bash
cd /srv/projects/hot-rank-web
uv pip install --python .venv-press/bin/python -r requirements-press-local.txt
.venv-press/bin/python -m pytest -q tests/newsletter/test_resend.py
bash tools/check_press_subscription.sh
```

新迁移在 `migrations/press_subscription.up.sql` 中幂等补充本地消息与 Resend 邮件、批次、联系人的映射。启动本地实例会自动执行。完整本地回滚仍由 `press_subscription.down.sql` 删除隔离 schema，操作前保留需要的数据。不要向生产库执行。

## 制刊对接

在单独的本地库上，以下命令只读取经编辑授权的完整期号目录，目录名须为期号。输入来自现有制刊输出，包含 metrics.json、归档 PDF、run 指向的定稿、回读报告和简报。无需读取原始邮件或试刊凭证。

```bash
.venv-press/bin/python -m hotrank.newsletter import-ready /path/to/approved/issues/013 --enqueue
```

只有 ready 且 verified、没有待复核标记、摘要条目与稿件逐一匹配、归档和定稿 PDF 相同的刊物可通过。此命令不发信。修订时指定更大的 `--revision`。完成事件也可调用 `ready.consume`，重复事件沿用原有去重逻辑。未向现有试刊任务注册任何新钩子。

## 正式开放前仍需配置

1. 部署可公开访问的 HTTPS 读者站点，验证阅读、管理、确认和退订入口。当前单封样刊不带未上线的个人动作链接。
2. 在单独的服务入口配置签名密钥，用 `create_app(store, webhook_secret=...)` 注册 `POST /api/press/webhooks/resend`。将该路径经受控 HTTPS 反向代理转给本机应用，只放行回调路径。不要向公网开放本地收件箱或后台。签名基于原始请求，验证时间与事件 ID，缺少配置时路由关闭。
3. 在 Resend 订阅 email.sent、email.delivered、email.delivery_delayed、email.failed、email.bounced、email.complained、email.suppressed、contact.updated。核对消息或批次、收件人、签名及去重标记。永久退信及投诉停投。联系人退订只影响已关联的订阅，旧事件不撤销后续重新确认。
4. 常规群发的 `Broadcasts.dispatch` 要求提前准备受控的独立分组、确认同意的地址集合与匹配的常规队列。代码不自动上传联系人。轻量版与简报版按语言及格式分批，每批最多 1,000 人。先建立草稿，提交前再次核对分组、刊物版本和订阅资格。冻结外部分组编辑直至投递完成，避免提交后发生名单变化。群发使用 Resend 的退订链接，管理入口申请个人链接。完整 PDF 和个人链接使用逐封接口，当前逐封适配器仅允许指定测试地址。
5. 在获得正式授权后，才接入真实联系人同步、生产发信任务和服务商回调，并在小范围核对退订、投递和限额。当前没有这些线上操作。
