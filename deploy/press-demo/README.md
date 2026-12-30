# HotDay Demo 的订阅服务

读者只访问 [demo.hotday.uk](https://demo.hotday.uk/)。[主站点配置](../demo/demo.hotday.uk.conf) 在同一域名下提供实时热榜、早晚刊、订阅、[可选的 Stripe 测试会员](../../docs/press-stripe-test.md) 和管理页。`press-demo.hotday.uk` 仅兼容已发邮件。浏览器打开旧链接会跳到同一路径，保留 `#live/…`。旧邮件的一键退订 POST 直接交给原服务处理。

## 运行边界

- 原热榜计时器 `hotday-demo.timer` 每五分钟生成首页和榜单。订阅服务 `hotday-preview` 只监听 `127.0.0.1:18875`，Nginx 仅向它转发 `/api/press/`、`/admin` 和 `/admin-ui/`。管理页每次刷新需重新登录。
- 沿用 `hotday-preview` 原有的 StateDirectory、PostgreSQL 和 systemd 凭证。保留 `/etc/hotday-preview/` 的 `resend.key`、`demo-recipient` 和 `demo-admin.key` 或现有本机覆盖路径。只给服务所需权限，凭证不进仓库、命令行和日志。保持正式发刊、试刊和真实名单隔离。
- 申请和投递均校验指定测试邮箱。每地址每小时最多申请五次，每 24 小时最多尝试 15 封，包含通知和管理试发。首次确认会真实发送匹配的样刊。服务只轮询未完成的 Resend 回执，不会定时发刊。邮件送达后的投诉仍需单独处理。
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
3. 在同一次切换中更新 `hotday-preview` 和两份站点配置，核对服务已使用 `https://demo.hotday.uk` 生成邮件链接。确认回环接口可用后执行 `nginx -t` 并平滑重载。将生成器切到 `/opt/hotday-demo/`，执行一次 `hotday-demo.service`。生成器只在托管首页启用订阅与受邀模式，保留实时热榜首屏和完整榜单。
4. 核对下列只读请求，预期管理接口在无凭证时返回 401，旧站首页返回 302。浏览器确认热榜、要闻、样刊和管理入口可用。不要用提交邮箱或试发按钮探测服务。

```bash
systemctl is-active hotday-preview hotday-demo.timer
curl -fsS https://demo.hotday.uk/ | grep -o '<html[^>]*>'
curl -fsS https://demo.hotday.uk/api/press/issues/latest | python3 -c 'import json,sys;print(json.load(sys.stdin)["number"])'
curl -sS -o /dev/null -w '%{http_code}\n' https://demo.hotday.uk/api/press/admin
curl -sSI https://press-demo.hotday.uk/
```

## 回退

紧急停发可单独停止 `hotday-preview`。恢复上一版服务、生成器、静态资源和快照，两份 Nginx 配置一起恢复并在 `nginx -t` 通过后平滑重载。保留原订阅数据和凭证，不执行本地清库命令。热榜计时器、共享 Nginx、试刊和正式站保持运行。
