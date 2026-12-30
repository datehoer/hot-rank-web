# HotDay 订阅体验站

独立站点 https://press-demo.hotday.uk/ 使用本目录的 Nginx 和 systemd 配置。旧 demo.hotday.uk 保持独立。这个入口不发布正式日报，也不运行定时发信。关闭体验站不会修改定稿、试刊或正式库。

## 运行边界

- 服务名为 hotday-preview。systemd 动态用户运行于 /opt/hotday-preview，监听 127.0.0.1:18875。仅从受控 HTTPS 代理对外提供读者、归档、下载和带鉴权的管理功能。管理页需要专用密钥，每次刷新后重新登录。无本地收件箱、SMTP 监听器或群发入口。
- 读者端必须使用指定测试地址。提交和投递分别校验，其他地址不能写入数据库。每小时每地址最多申请五次，单站每 24 小时至多尝试 15 封，含通知和管理操作。管理员试发也是向该地址真实投递，切勿用来探测状态。
- 初次确认自动触发匹配的首份样刊。每约 20 秒只核对未完成的 Resend 邮件状态，不会定时发送。按邮件 ID 和地址双重匹配后记录送达。没有注册公开 Webhook，送达后的投诉等变化需在正式接入前单独处理。
- 私密配置在运行账户之外，由 systemd 的 LoadCredential 单独交付。不要在日志或命令行放凭证。轮换时更新服务文件指向的受限文件并重启该服务。不要给体验站配置真实用户列表或交付面向正式站的账户。
- systemd StateDirectory 下的 PostgreSQL 仅服务该站，启动应用幂等迁移和 010–013 样刊。正常重启保留历史和去重状态。维护时保留该目录。
- 本次服务用既有 API 密钥，该密钥具有超过发送本身的权限。建议轮换为隔离的专用凭证，并保留读取本服务回执所需的授权。禁止公开任何密钥。

## 构建和核对

仓库中的服务模板从 `/etc/hotday-preview/` 读取 `resend.key`、`demo-recipient` 和 `demo-admin.key`。部署前先核对机器上已有的凭据位置，按需在本机覆盖 `LoadCredential` 路径。不要将这些文件放入项目。

用 Linux、Python 3.12 和 Node 22。前端使用 vue-ui 下的 node press-local.mjs。服务虚拟环境只需 requirements-press-local.txt 开头的应用依赖至 reportlab，以及 psutil、standardwebhooks。不要复制工作区环境或本地收件箱。

发布目录仅需下列内容，归 root 所有，服务用户只读。

- hotrank/__init__.py、hotrank/press 下的 __init__.py 和 mail_preview.py。
- hotrank/newsletter 下的 __init__.py、demo.py、admin.py、app.py、archive.py、db.py、mail.py、queue.py、readers.py、resend.py、samples.py、sandbox.py。
- migrations/press_subscription.up.sql、.press-local 下的 reader 和 admin 构建产物、vue-ui/src/preview/public/sample 下的公开样刊。
- 独立 venv 目录。先隔离测试，核对产物哈希，验证 systemd 进程与本机只读路由，再测试 Nginx 配置并平滑重载。Cloudflare 使用单独的代理 CNAME，与原 demo 指向同一源站。不要替换已有记录。

无发信的验收命令如下。

```bash
systemctl is-active hotday-preview
systemctl is-enabled hotday-preview
curl -fsS https://press-demo.hotday.uk/api/press/issues/latest | python3 -c 'import json,sys;print(json.load(sys.stdin)["number"])'
.venv-press/bin/python -m pytest -q tests/newsletter/test_pilot.py
```

## 下线与回滚

紧急停发只需停掉 hotday-preview。正式下线时只移除本次新增的 press-demo CNAME，停用该服务，移走对应 Nginx 配置并验证 nginx -t 后平滑重载。保留站点数据、密钥和上次发布目录直到确认不再需要。不要停止共享 Nginx、原 Demo 或原试刊计时器，不运行删除 schema 的本地回滚命令。
