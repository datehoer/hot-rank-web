# HotDay Demo 的订阅服务

读者只访问 [demo.hotday.uk](https://demo.hotday.uk/)。[主站点配置](../demo/demo.hotday.uk.conf) 在同一域名下提供实时热榜、早晚刊、订阅、[可选的 Stripe 测试会员](../../docs/press-stripe-test.md) 和管理页。`press-demo.hotday.uk` 仅兼容已发邮件。浏览器打开旧链接会跳到同一路径，保留 `#live/…`。旧邮件的一键退订 POST 直接交给原服务处理。

## 运行边界

- 原热榜计时器 `hotday-demo.timer` 每五分钟生成首页和榜单。订阅服务 `hotday-preview` 只监听 `127.0.0.1:18875`，Nginx 仅向它转发 `/api/press/`、`/admin` 和 `/admin-ui/`。管理员控制台每次刷新需重新登录。读者可在首页用邮箱验证码登录，登录状态和管理员权限相互独立。
- 沿用 `hotday-preview` 原有的 StateDirectory、PostgreSQL 和 systemd 凭证。保留 `/etc/hotday-preview/` 的 `resend.key`、`demo-recipient` 和 `demo-admin.key` 或现有本机覆盖路径。只给服务所需权限，凭证不进仓库、命令行和日志。保持正式发刊、试刊和真实名单隔离。
- 同一邮箱的每次登录有独立的会话。前台点击、滚动或按键触发 `POST /api/press/auth/activity`，通常每五分钟最多一次。服务端按最近活动延长 30 天，最长到本次登录后 90 天。浏览器有效期累计延长五分钟或原有效期不足七天时更新 Cookie。被动读取 `GET /api/press/auth/session` 不续期。登录设备管理使用 `auth/devices`、`auth/revoke` 和 `auth/logout-all`。
- 设置 `HOTDAY_DEMO_PUBLIC_MAIL=1` 时，通过格式校验的邮箱可以申请登录验证码。登录本身不会开通会员或恢复收刊。订阅弹窗展示免费样刊和 Pro 月付、年付价格。确认免费样刊会尝试投递一期含 PDF 链接的正文。付费方案登录并确认后进入 Stripe 测试结账，只有服务端已核验且有效的 Pro 会员可设置收刊偏好、手动领取带 PDF 附件的样刊。每个邮箱在所有方案中累计限领一期，退订重订或升级不重发。没有定时发刊。管理后台仅允许向固定的 `recipient` 试发和核对回执。
- 先更新订阅服务再切换前端。服务启动时为 `stripe_test_memberships` 添加可空的 `checkout_locale` 列。旧版前端未传语言时使用读者原有语言。新前端传入网站当前语言，已登录账户使用 `full_email`，旧链接和过期提示继续使用遮罩。
- 登录验证码与原订阅、管理链接共用限额。每个邮箱间隔至少 60 秒，每小时最多 3 次，每个 IP 每小时最多 10 次。从同一邮箱或 IP 发生第 3 次申请开始，需要完成一次性算术验证。Nginx 用已核实的 `$remote_addr` 覆盖 `X-Real-IP`，服务只接受来自本机反代的地址。使用 CDN 时，确认 Nginx 仅信任已配置的 CDN 出口。
- 公开模式全站滚动 24 小时最多尝试 100 封，含登录验证码、确认信、管理链接、首次样刊和管理员试发。Resend 自身配额另计。后台按各自的消息编号和收件地址轮询 30 天内的回执，遇到退信、投诉或投递抑制会自动停止向有关地址发信。超过监测期限的反馈需另行处理。
- 切换时保留原有 DNS 和证书。两个 Nginx 文件一起加载，共用主配置定义的限流区。CDN 对订阅接口和管理路径绕过缓存，避免记录一键退订路径和私人邮件链接。

## 构建与切换

使用 Linux、Python 3.12 和 Node 22。在干净的构建目录内安装依赖后，从仓库根目录执行以下命令。只生成一份读者页面，管理端单独构建。

```bash
cd vue-ui
HOTDAY_SANDBOX=1 VITE_API_BASE_URL=https://hotrank-api.hotday.uk node preview.mjs snapshot
node_modules/.bin/vite build src/press-admin --config vite.config.ts --base /admin-ui/ \
  --outDir "$PWD/../.press-local/admin" --emptyOutDir
```

1. 保留上一版服务、两份 Nginx 配置、前端资源、生成器及首页快照。备份原订阅库。新版本的 `/opt/hotday-preview` 包含 `hotrank/__init__.py`、`hotrank/press/{__init__,mail_preview}.py`、`hotrank/newsletter/` 的 Python 源码、`migrations/press_subscription.up.sql`、`.press-local/admin`、`vue-ui/src/preview/public/sample/` 和独立的 `venv`。依赖参照 [requirements-press-local.txt](../../requirements-press-local.txt)。只复制构建成品，排除运行数据、本机收件箱和凭证。
2. 将 `.press-local/reader/` 中的 `assets/`、`licenses/`、`sample/` 装入 `/var/www/demo.hotday.uk/`，保留旧版静态资源和 `index.html → feed/index.html` 软链接。将 `.press-local/renderer/` 中的 `index.html`、`snapshot.mjs` 和 [update.mjs](../demo/update.mjs) 在暂存目录配套准备好。渲染器和原始模板必须留在公开目录外。
3. 确保服务端包含 `account.py` 和新版 `migrations/press_subscription.up.sql`。启动时会增量创建登录、会话和读者热榜设置表。先备份订阅库并部署后端，核对 `newsletter.reader_layouts`、`subscribers.reader_key` 和 `reader_sessions.device_id` 等字段已就绪，再切换前端。旧会话按原到期时间回推 30 天，迁移不改变原到期日。登录后，`POST /api/press/auth/layout` 按账号保存改动字段。Nginx 仅向 `/api/press/auth/` 转发 `hotday_reader` Cookie，其他接口仍不转发 Cookie。匿名访问 `/api/press/auth/session` 应返回 `{"authenticated":false}`。在同一次切换中更新 `hotday-preview` 和两份站点配置，核对服务已使用 `https://demo.hotday.uk` 生成邮件链接。确认回环接口可用后执行 `nginx -t` 并平滑重载。将生成器切到 `/opt/hotday-demo/`，执行一次 `hotday-demo.service`。生成器只在托管首页启用订阅与样刊提示，保留实时热榜首屏和完整榜单。
4. 核对下列只读请求，预期管理接口在无凭证时返回 401，旧站首页返回 302。浏览器确认热榜、要闻、样刊和管理入口可用。健康检查不提交邮箱。验收真实发信链路时可用 [Resend 官方模拟地址](https://resend.com/docs/dashboard/emails/send-test-emails)，该测试会占用额度。

```bash
systemctl is-active hotday-preview hotday-demo.timer
curl -fsS https://demo.hotday.uk/ | grep -o '<html[^>]*>'
curl -fsS https://demo.hotday.uk/api/press/issues/latest | python3 -c 'import json,sys;print(json.load(sys.stdin)["number"])'
curl -sS -o /dev/null -w '%{http_code}\n' https://demo.hotday.uk/api/press/admin
curl -sSI https://press-demo.hotday.uk/
```

## 回退

要恢复受邀模式，将 `HOTDAY_DEMO_PUBLIC_MAIL` 设为 `0`，重新加载 systemd 并重启 `hotday-preview`。此时每 24 小时恢复为 15 封上限，申请和投递只接受固定邮箱。紧急停发可单独停止 `hotday-preview`。恢复上一版服务、生成器、静态资源和快照，两份 Nginx 配置一起恢复并在 `nginx -t` 通过后平滑重载。保留原订阅数据和凭证，不执行本地清库命令。热榜计时器、共享 Nginx、试刊和正式站保持运行。
