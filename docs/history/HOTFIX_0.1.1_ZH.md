# v0.1.1 导出按钮修复：服务器升级步骤

这个版本修复：

- PDF、长图和加密 HTML 点击后没有明显反应；
- Safari、iPhone、iPad 对 Blob 下载链接读取较慢，链接被过早撤销；
- 导出失败时页面没有显示错误；
- PWA 首页长期使用旧缓存，服务器升级后仍可能显示旧按钮代码。

升级不会删除 PostgreSQL 数据卷，也不会覆盖服务器现有的 `.env.production`。仍然建议先备份。

## 第 1 步：服务器上备份数据库

```bash
cd /opt/policy-review
mkdir -p ~/policy-review-backups
BACKUP=~/policy-review-backups/policy-review-before-0.1.1-$(date +%Y%m%d-%H%M%S).dump
sudo docker compose --env-file .env.production exec -T postgres pg_dump -U policy_review -Fc policy_review > "$BACKUP"
ls -lh "$BACKUP"
```

确认备份文件大小不是 0。

## 第 2 步：在 Windows PowerShell 上传修复包

```powershell
scp "D:\保单检视\release\policy-review-v0.1.1-source.zip" YOUR_SSH_USER@YOUR_SERVER_IP:/tmp/
scp "D:\保单检视\release\SHA256SUMS.txt" YOUR_SSH_USER@YOUR_SERVER_IP:/tmp/
```

连接时由你自己输入服务器密码。

## 第 3 步：服务器上校验文件

```bash
cd /tmp
sha256sum -c SHA256SUMS.txt
```

必须显示：

```text
policy-review-v0.1.1-source.zip: OK
```

## 第 4 步：停止业务容器并覆盖源码

这不会停止 Hermes 的系统 Caddy。

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production stop api worker web caddy
sudo unzip -o /tmp/policy-review-v0.1.1-source.zip -d /opt/policy-review
sudo chown -R "$(id -u):$(id -g)" /opt/policy-review
chmod 600 /opt/policy-review/.env.production
```

## 第 5 步：重建并启动

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production build
sudo docker compose --env-file .env.production run --rm migrate
sudo docker compose --env-file .env.production up -d
sudo docker compose --env-file .env.production ps -a
```

正常状态：`postgres`、`redis`、`api`、`worker`、`web`、`caddy` 运行，`migrate` 为 `Exited (0)`。

## 第 6 步：检查版本

```bash
curl -fsS https://review.example.com/api/health
```

返回内容中的版本必须是：

```json
"version":"0.1.1"
```

## 第 7 步：让浏览器加载新前端

- Windows：打开系统后按 `Ctrl+F5`；
- iPhone/iPad：关闭该网页的所有标签，再重新打开完整地址 `https://review.example.com`；
- 如果仍显示旧页面，先用无痕/隐私窗口打开验证；安装到主屏幕的旧 PWA 可先删除，再重新添加。

新版本点击导出后会立即显示“正在生成…”。桌面浏览器会开始下载；iPhone/iPad 会打开预览页，可使用系统“分享”或“存储到文件”。

## 第 8 步：再次测试

1. 打开已经确认的报告；
2. 密码框留空，点击 PDF；
3. 点击长图；
4. 输入至少 6 位密码，点击加密 HTML；
5. 如果失败，页面现在会显示明确错误。

需要查看日志时执行：

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production logs --since=10m --tail=300 api caddy
```

