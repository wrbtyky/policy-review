# v0.2.0 自动解读增强版：傻瓜式升级说明

这个版本增加了不依赖 AI 的家庭保障自动解读、保障亮点、待核对事项、附加险识别、受益人信息和未来十年缴费计划。

升级不会删除原有客户记录。为了让旧记录拥有附加险、受益人和未来十年缴费字段，升级完成后需要重新上传一次原始 PDF。

## 第一步：备份数据库

登录服务器后，逐行执行：

```bash
cd /opt/policy-review
mkdir -p ~/policy-review-backups
BACKUP=~/policy-review-backups/policy-review-before-0.2.0-$(date +%Y%m%d-%H%M%S).dump
sudo docker compose --env-file .env.production exec -T postgres pg_dump -U policy_review -Fc policy_review > "$BACKUP"
ls -lh "$BACKUP"
```

最后一行应该能看到一个 `.dump` 备份文件。

## 第二步：在 Windows 上传升级包

打开 Windows PowerShell，执行：

```powershell
scp "D:\保单检视\release\policy-review-v0.2.0-source.zip" YOUR_SSH_USER@YOUR_SERVER_IP:/tmp/
scp "D:\保单检视\release\SHA256SUMS.txt" YOUR_SSH_USER@YOUR_SERVER_IP:/tmp/
```

系统询问密码时，输入服务器 `YOUR_SSH_USER` 账号的密码。输入密码时屏幕不显示字符，这是正常现象。

## 第三步：在服务器校验升级包

```bash
cd /tmp
sha256sum -c SHA256SUMS.txt
```

必须显示：

```text
policy-review-v0.2.0-source.zip: OK
```

## 第四步：停止旧容器并升级

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production stop api worker web caddy
sudo unzip -o /tmp/policy-review-v0.2.0-source.zip -d /opt/policy-review
sudo chown -R "$(id -u):$(id -g)" /opt/policy-review
chmod 600 /opt/policy-review/.env.production
sudo docker compose --env-file .env.production build
sudo docker compose --env-file .env.production run --rm migrate
sudo docker compose --env-file .env.production up -d
```

## 第五步：确认服务正常

```bash
curl -fsS https://review.example.com/api/health
```

结果中必须包含：

```json
"version":"0.2.0"
```

再执行：

```bash
sudo docker compose --env-file .env.production ps
```

主要容器应显示 `Up` 或 `running`。

## 第六步：刷新手机和电脑页面

- Windows 浏览器按 `Ctrl+F5`。
- iPhone 或 iPad 关闭原来的网页标签，再重新打开 `https://review.example.com`。
- 如果仍显示旧页面，清除该网站的缓存后重新打开。

## 第七步：重新上传原始 PDF

旧记录仍然保留，但只有重新解析原始 PDF 后，报告才会包含：

- 附加险识别
- 受益人信息
- 未来十年缴费计划
- 家庭保障自动解读
- 家庭保障亮点
- P0、P1、P2 待核对事项

重新上传并确认数据后，再导出新的 PDF、长图或加密 HTML。

## 出现问题时回滚

升级包不会删除数据库。如果网页无法打开，先执行：

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production logs --tail=200 api web caddy
```

把输出完整复制给 Codex，不要自行删除数据库目录或 Docker 数据卷。
