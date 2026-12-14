# v0.2.1 使用声明与七天删除：傻瓜式升级说明

本次升级增加三项上传前强制确认，并真正执行服务器数据最长保留 7 天的规则。

- 三项声明未全部勾选时，不显示可用的上传入口。
- 即使绕过网页直接请求 API，未携带当前声明版本也会被拒绝。
- 原始 PDF、解密副本、密码及页面预览仍按原规则在处理后立即清理。
- 结构化客户资料、审核结果、AI 会话、集成映射及相关审计记录在创建满 7 天后自动级联删除。
- 上传任务记录中可能出现的原文件名会在任务过期后直接删除。

## 第一步：备份数据库

登录服务器后逐行执行：

```bash
cd /opt/policy-review
mkdir -p ~/policy-review-backups
BACKUP=~/policy-review-backups/policy-review-before-0.2.1-$(date +%Y%m%d-%H%M%S).dump
sudo docker compose --env-file .env.production exec -T postgres pg_dump -U policy_review -Fc policy_review > "$BACKUP"
ls -lh "$BACKUP"
```

## 第二步：上传升级包

在 Windows PowerShell 执行：

```powershell
scp "D:\保单检视\release\policy-review-v0.2.1-source.zip" YOUR_SSH_USER@YOUR_SERVER_IP:/tmp/
scp "D:\保单检视\release\SHA256SUMS.txt" YOUR_SSH_USER@YOUR_SERVER_IP:/tmp/
```

## 第三步：校验升级包

回到服务器执行：

```bash
cd /tmp
sha256sum -c SHA256SUMS.txt
```

必须显示：

```text
policy-review-v0.2.1-source.zip: OK
```

## 第四步：升级并重启

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production stop api worker web caddy
sudo unzip -o /tmp/policy-review-v0.2.1-source.zip -d /opt/policy-review
sudo chown -R "$(id -u):$(id -g)" /opt/policy-review
grep -q '^APP_DATA_RETENTION_DAYS=' .env.production || echo 'APP_DATA_RETENTION_DAYS=7' >> .env.production
sudo docker compose --env-file .env.production build
sudo docker compose --env-file .env.production run --rm migrate
sudo docker compose --env-file .env.production up -d
```

## 第五步：检查运行状态

```bash
curl -fsS https://review.example.com/api/health
```

结果应包含：

```json
"version":"0.2.1"
"retention":{"days":7}
```

再执行：

```bash
sudo docker compose --env-file .env.production ps
sudo docker compose --env-file .env.production logs --tail=100 worker
```

`worker` 必须处于运行状态，因为七天自动删除由它每分钟检查一次。

再为服务器数据库备份增加七天自动清理规则：

```bash
(crontab -l 2>/dev/null; echo "20 3 * * * find \"\$HOME/policy-review-backups\" -type f -name 'policy-review-*.dump' -mtime +6 -delete") | sort -u | crontab -
crontab -l
```

## 第六步：刷新网页

- Windows 浏览器按 `Ctrl+F5`。
- iPhone 或 iPad 关闭旧网页标签后重新打开 `https://review.example.com`。
- 登录后应先看到“使用前请确认”，三项全部勾选后才能进入上传页面。

## 重要说明

七天从客户结构化资料创建时间开始计算。到期后删除不可恢复，因此需要长期保存的正式报告，请由操作人在到期前导出并自行妥善保管。操作人下载、截图、转发或另行创建的备份不属于系统自动清理范围。如果云服务商启用了整机快照或云硬盘备份，也必须把快照保留期设置为不超过 7 天。
