# v0.1.5 表格内容居中版：升级说明

v0.1.5 在 v0.1.4 手机/iPad 全景表格版基础上，将网页、PDF、长图和加密 HTML 中的表头与表格内容统一水平、垂直居中。长产品名称仍会自动换行。

可以从任意旧版本直接升级。

## 1. 备份数据库

```bash
cd /opt/policy-review
mkdir -p ~/policy-review-backups
BACKUP=~/policy-review-backups/policy-review-before-0.1.5-$(date +%Y%m%d-%H%M%S).dump
sudo docker compose --env-file .env.production exec -T postgres pg_dump -U policy_review -Fc policy_review > "$BACKUP"
ls -lh "$BACKUP"
```

## 2. 在 Windows PowerShell 上传

```powershell
scp "D:\保单检视\release\policy-review-v0.1.5-source.zip" YOUR_SSH_USER@YOUR_SERVER_IP:/tmp/
scp "D:\保单检视\release\SHA256SUMS.txt" YOUR_SSH_USER@YOUR_SERVER_IP:/tmp/
```

## 3. 在服务器校验并升级

```bash
cd /tmp
sha256sum -c SHA256SUMS.txt
```

必须显示：

```text
policy-review-v0.1.5-source.zip: OK
```

然后执行：

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production stop api worker web caddy
sudo unzip -o /tmp/policy-review-v0.1.5-source.zip -d /opt/policy-review
sudo chown -R "$(id -u):$(id -g)" /opt/policy-review
chmod 600 /opt/policy-review/.env.production
sudo docker compose --env-file .env.production build
sudo docker compose --env-file .env.production run --rm migrate
sudo docker compose --env-file .env.production up -d
```

## 4. 检查版本

```bash
curl -fsS https://review.example.com/api/health
```

必须包含：

```json
"version":"0.1.5"
```

Windows 浏览器按 `Ctrl+F5`；iPhone/iPad 关闭旧标签后重新打开网站。已有正确记录不需要重新上传 PDF，直接查看或重新导出即可。
