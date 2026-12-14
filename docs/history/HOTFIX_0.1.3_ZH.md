# v0.1.3 表格式报告升级：一步步操作

v0.1.3 重新设计了 PDF、长图和加密 HTML，解决“只有产品清单、没有分析价值”的问题。

新版报告包含：

- 5 个核心指标；
- 按六大险种整理的保单结构；
- 原报告保障责任汇总；
- 家庭成员 × 险种矩阵；
- 未来 12 个月缴费计划；
- 按险种分组的 Excel 式保单明细表；
- 人工核对事项、顾问信息和微信二维码。

本升级包同时包含 v0.1.1 的导出按钮修复和 v0.1.2 的产品名称错配修复。服务器无论是 v0.1.0、v0.1.1 还是 v0.1.2，都可以直接升级。

## 第 1 步：服务器备份数据库

在服务器终端执行：

```bash
cd /opt/policy-review
mkdir -p ~/policy-review-backups
BACKUP=~/policy-review-backups/policy-review-before-0.1.3-$(date +%Y%m%d-%H%M%S).dump
sudo docker compose --env-file .env.production exec -T postgres pg_dump -U policy_review -Fc policy_review > "$BACKUP"
ls -lh "$BACKUP"
```

确认最后显示的备份文件大小不是 `0`。

## 第 2 步：在 Windows 上传升级包

打开 Windows PowerShell，执行：

```powershell
scp "D:\保单检视\release\policy-review-v0.1.3-source.zip" YOUR_SSH_USER@YOUR_SERVER_IP:/tmp/
scp "D:\保单检视\release\SHA256SUMS.txt" YOUR_SSH_USER@YOUR_SERVER_IP:/tmp/
```

出现密码提示时输入服务器账号 `YOUR_SSH_USER` 的密码。输入过程不显示字符属于正常现象。

## 第 3 步：校验升级包

回到服务器终端执行：

```bash
cd /tmp
sha256sum -c SHA256SUMS.txt
```

必须显示：

```text
policy-review-v0.1.3-source.zip: OK
```

## 第 4 步：覆盖程序文件

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production stop api worker web caddy
sudo unzip -o /tmp/policy-review-v0.1.3-source.zip -d /opt/policy-review
sudo chown -R "$(id -u):$(id -g)" /opt/policy-review
chmod 600 /opt/policy-review/.env.production
```

这里只会短暂停止保单检视网站，不会停止或修改 Hermes 的系统 Caddy。

## 第 5 步：重建并启动

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production build
sudo docker compose --env-file .env.production run --rm migrate
sudo docker compose --env-file .env.production up -d
sudo docker compose --env-file .env.production ps -a
```

正常情况下，`postgres`、`redis`、`api`、`worker`、`web`、`caddy` 都处于运行状态；`migrate` 显示 `Exited (0)` 表示迁移正常完成。

## 第 6 步：确认服务器版本

```bash
curl -fsS https://review.example.com/api/health
```

返回结果必须包含：

```json
"version":"0.1.3"
```

## 第 7 步：重新导出报告

1. 打开 `https://review.example.com`；
2. Windows 按 `Ctrl+F5` 强制刷新；iPhone/iPad 关闭旧标签后重新打开；
3. 打开已经确认的检视记录；
4. 分别点击 PDF、长图和加密 HTML；
5. 按钮显示“正在生成……”时耐心等待，不要重复点击；30 张保单的长图通常比旧版更大，生成需要一点时间。

如果当前检视记录里的 30 张保单名称、被保险人和日期已经正确，升级后直接重新导出即可，不需要再次上传 PDF。

如果当前记录仍出现“产品名称待确认”或产品错位，请升级后重新上传原始 PDF，再使用新记录导出。以前已经下载到电脑里的旧报告文件不会自动改变。

## 如果仍有问题

执行以下命令，把输出完整发给 Codex：

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production logs --since=15m --tail=400 api worker caddy
```
