# HotDay Demo 的 Stripe 测试会员

热榜、全球早晚刊、邮件订阅和会员管理共用一个读者入口。按[部署说明](../deploy/press-demo/README.md)切换后，读者只需要 `demo.hotday.uk`。读者先选方案。免费样刊只需验证邮箱，Pro 需完成 Stripe 测试结账才能进入会员中心。公开刊物、在线 PDF 和归档仍可直接访问。

## 在这台电脑启动

首次安装需要 Python 3.12、uv、Node 和 npm。启动器在项目内安装 [Stripe CLI](https://docs.stripe.com/stripe-cli)。从仓库根目录启动。

```bash
bash tools/start_demo.sh --stripe-test
```

启动器准备本地虚拟环境、构建、独立数据库和四期样刊。首次或授权过期时，在 Stripe 的浏览器窗口选择已有账号下的 Test mode，核对终端显示的设备码并允许访问。这个步骤授权本机的 `hotday-demo` 命令行配置。不要把密码、密钥、管理链接或配对链接发给别人。脚本只在测试环境中创建或复用 HotDay Pro (Test) 的两个价格，月付 2.99 美元、年付 29.99 美元。新订单直接按所选价格模拟付款，不再发放新试用。旧订单已有试用保留至原期限。脚本会随服务启动和停止 Stripe 事件转发，按 Ctrl+C 结束。

不传 `--stripe-test` 可离线体验订阅，依赖安装好后也可直接用 `.venv-press/bin/python -m hotrank.newsletter serve`。此时不显示会员区，不挂载测试付款接口。CLI 的 `--read-only` 模式仅用于旧热榜回归。

1. 打开[订阅页](http://127.0.0.1:18775/#live/subscribe)，先选 HotDay Pro 月付、年付或免费样刊。页面从 `GET /api/press/billing/plans` 读取已核验的美元价格。付费服务未启用时不接受 Pro 申请。
2. 本地测试可填 `reader@example.test`，邮件仅写入[本地收件箱](http://127.0.0.1:18776/)。[线上 Demo](https://demo.hotday.uk/#live/subscribe) 可使用普通邮箱。点击最新邮件链接核对方案。每封邮件只绑定当次申请，打开链接本身不发起支付。
3. 免费样刊确认后，首次领取会排队发送一期含 PDF 下载链接的正文。已确认邮箱可通过邮件链接领取或查看领取情况。申请 Pro 仅验证邮箱，不自动寄刊。继续订阅会在当前标签页打开 [Stripe 测试结账](https://docs.stripe.com/testing)，用测试卡 `4242 4242 4242 4242`、未来的有效期、任意三位安全码及虚构的测试资料。页面只示范这一张卡，Stripe 仍按测试环境规则处理其他测试卡。
4. 返回时用当前标签页临时保存的私人链接重新核对服务端会员状态。未付订单可继续或放弃后换方案。换浏览器、超时或已禁用标签页存储时可以[凭邮件找回](https://demo.hotday.uk/#live/manage)。不能根据返回地址判断付款成功。
5. 有效 Pro 在会员中心可更改收刊偏好、选择早刊或晚刊和邮件格式、保存并领取附带 PDF 的样刊，以及关闭或恢复自动续订。Demo 每个邮箱合计限领一期，不每日投递，已领取的免费样刊不会在升级后重发。手动领取不受星期几影响。邮件服务仍受全站发信上限约束。
6. 退订邮件不会变更会员续订。已退订但有未结束会员或待完成付款时，可通过[获取管理链接](https://demo.hotday.uk/#live/manage)主动申请 24 小时有效的会员专用链接。该链接只能管理既有会员或放弃待完成付款，不能修改收刊偏好或新开会员。

## 部署到统一入口时配置测试付款

在准备好的 Stripe 测试环境创建两个测试价格，可重复执行。检查命令只读取配置和价格。

```bash
export PATH="$PWD/.venv-press/node_modules/.bin:$PATH"
stripe login --project-name hotday-demo
.venv-press/bin/python -m hotrank.newsletter.stripe_test setup
.venv-press/bin/python -m hotrank.newsletter.stripe_test check
```

服务器无需安装 CLI。使用同一套测试环境，在 Stripe 中为 `https://demo.hotday.uk/api/press/webhooks/stripe` 设置[快照事件通知](https://docs.stripe.com/webhooks)。事件列表见 [EVENTS](../hotrank/newsletter/stripe_test.py)。仅需 Checkout 完成及过期、订阅创建或变更或暂停或恢复或删除、账单付款成功或失败。服务端读取价格和订阅、创建和读取及过期 Checkout 会话、修改续订。为该环境分配最小权限的测试密钥，并单独保存这个通知端点的签名密钥。不要使用 CLI 转发器的临时签名配置。

通过 `hotday-preview.service` 的可选 systemd 覆盖文件加载以下两项。密钥文件由系统管理员私有保管，仓库只存配置名。

```ini
[Service]
LoadCredential=stripe-test:/etc/hotday-preview/stripe-test.key
LoadCredential=stripe-webhook:/etc/hotday-preview/stripe-webhook.key
```

重载 systemd 配置并重启该服务后生效。服务在启动时核对测试价格、币种、周期及所属商品。缺少配置、出现正式密钥或价格校验失败时不启用支付。撤下两项配置并重启即可关闭入口，既有 Stripe 测试订阅独立存在。正式密钥和真实支付没有开关。

## 重复购买和取消

只有已验证邮箱的读者能发起测试结账。未完成的同一笔结账会复用原会话。选择「取消自动续订」后，试用或会员持续到本期结束，这期间无法再买一份。重新订阅邮件、修改套餐或恢复续订都不会重新获得已使用的试用期。

测试模式不真实扣款。重复操作仍会消耗服务器和 Stripe 接口资源，所以同一读者的所有管理链接共享下列滚动限额。

| 操作 | 每位读者的上限 |
| --- | --- |
| 新建结账 | 每小时 5 次 |
| 发起或继续结账 | 每分钟合计 10 次 |
| 放弃待完成付款 | 每分钟 6 次 |
| 查询会员状态 | 每分钟 15 次 |
| 恢复自动续订 | 每小时 3 次 |
| 关闭自动续订 | 每分钟 6 次 |

新建结账同时计入小时和分钟限额。恢复和关闭续订分别计数，用尽恢复次数后仍可关闭续订。每次有效管理请求在访问 Stripe 之前计数，即使随后遇到网络超时或状态冲突，也会占用对应的请求额度。超限时返回 HTTP 429，不再调用 Stripe，待最早一笔离开计时范围后可重试。限额按数据库实际时间计算，重启服务或换管理链接都不会重置。Stripe 发来的签名通知独立处理。

## 状态与验收

- 等待付款的会话绑定服务器生成的随机标识。每位读者同时只有一个当前方案，连续点击复用同一会话。浏览器无法提交金额、价格 ID 或任意回跳地址。首次测试试用的使用记录在重新订阅邮件后保留。
- 返回页不授予资格。签名通过后只处理本地已知对象，并重新从 Stripe 读取状态。重复通知按事件 ID 去重，原始事件、卡资料和管理链接不落库。未收到通知时，管理页刷新也会主动核对。仅有效期内的 active 和 trialing 显示 Pro 资格。Stripe 使用真实时间，本地邮件演练时钟不改变会员有效期。
- `bash tools/check_press_subscription.sh` 使用隔离数据库、回环 SMTP、模拟的 Stripe 接口及签名样例。浏览器测试覆盖三档屏宽、独立标签页打开邮件、当前页结账、取消和继续、未付款返回、免费转 Pro、关闭续订及退订后找回管理权限。不会调用真实 Stripe 或发出外部邮件。外部联调需要上述账号授权。
