# v0.1.2 产品名称与保单错配修复：一步步升级

这个版本同时包含两类修复：

- v0.1.1 的 PDF、长图、加密 HTML 导出按钮修复；
- v0.1.2 的产品名称、被保险人、生效日期错配与“待确认”修复。

无论服务器现在是 v0.1.0 还是 v0.1.1，都可以直接升级到 v0.1.2，不需要先安装中间版本。

> 升级不会删除数据库，也不会覆盖服务器中的 `.env.production`。但已经解析完成的旧报告不会自动改变；升级成功后，请重新上传一次原 PDF，生成一条新的检视记录。

## 第 1 步：先备份数据库

在服务器终端执行：

```bash
cd /opt/policy-review
mkdir -p ~/policy-review-backups
BACKUP=~/policy-review-backups/policy-review-before-0.1.2-$(date +%Y%m%d-%H%M%S).dump
sudo docker compose --env-file .env.production exec -T postgres pg_dump -U policy_review -Fc policy_review > "$BACKUP"
ls -lh "$BACKUP"
```

最后一行会显示备份文件。只要文件大小不是 `0`，就可以继续。

## 第 2 步：从 Windows 上传升级包

在你自己的 Windows PowerShell 中执行：

```powershell
scp "D:\保单检视\release\policy-review-v0.1.2-source.zip" YOUR_SSH_USER@YOUR_SERVER_IP:/tmp/
scp "D:\保单检视\release\SHA256SUMS.txt" YOUR_SSH_USER@YOUR_SERVER_IP:/tmp/
```

出现密码提示时，输入服务器账号 `YOUR_SSH_USER` 的密码。输入密码时屏幕不会显示字符，这是正常现象。

## 第 3 步：确认升级包没有损坏

回到服务器终端执行：

```bash
cd /tmp
sha256sum -c SHA256SUMS.txt
```

必须看到：

```text
policy-review-v0.1.2-source.zip: OK
```

如果没有显示 `OK`，不要继续，重新上传两个文件。

## 第 4 步：覆盖旧程序

在服务器终端执行：

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production stop api worker web caddy
sudo unzip -o /tmp/policy-review-v0.1.2-source.zip -d /opt/policy-review
sudo chown -R "$(id -u):$(id -g)" /opt/policy-review
chmod 600 /opt/policy-review/.env.production
```

这一步只会短暂停止保单检视网站，不会停止或修改同一台服务器上的 Hermes 系统 Caddy。

## 第 5 步：重建并启动

继续执行：

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production build
sudo docker compose --env-file .env.production run --rm migrate
sudo docker compose --env-file .env.production up -d
sudo docker compose --env-file .env.production ps -a
```

构建可能需要几分钟。正常情况下：

- `postgres`、`redis`、`api`、`worker`、`web`、`caddy` 都是运行状态；
- `migrate` 显示 `Exited (0)` 属于正常完成，不是报错。

## 第 6 步：检查版本

执行：

```bash
curl -fsS https://review.example.com/api/health
```

返回结果必须包含：

```json
"version":"0.1.2"
```

## 第 7 步：重新加载网页

- Windows 浏览器：打开网站后按 `Ctrl+F5`；
- iPhone/iPad：关闭网站的所有标签页，再重新打开 `https://review.example.com`；
- 如果安装过主屏幕 PWA 且仍显示旧页面，可以先删除 PWA，再从 Safari 重新添加。

## 第 8 步：重新导入原 PDF

这一点很重要：旧报告保存的是当时的审核快照，不会被后台偷偷修改。

1. 新建一次保单检视；
2. 重新上传原始 58 页 PDF；
3. 输入 PDF 密码并等待解析；
4. 检查产品名称、被保险人和生效日期；
5. 新记录确认无误后，再导出 PDF、长图或加密 HTML；
6. 原来的错误记录可以暂时保留作对比，也可以确认新记录无误后再删除。

本次真实样本回归结果应为：30 张保单，所有 30 张均能识别产品名称、被保险人和生效日期；旧系统遗漏的 `T100**0001` 示例旧保单仍保留。

## 如果升级后仍有问题

先执行下面的日志命令，然后把完整输出发给 Codex：

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production logs --since=15m --tail=400 api worker caddy
```

如果网页显示的版本不是 v0.1.2，再执行：

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production ps -a
sudo docker compose --env-file .env.production images
```
