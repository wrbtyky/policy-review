# v0.1.4 手机/iPad 全景表格版：升级说明

v0.1.4 把原来只能在电脑端查看的多视角呈现方式正式搬进网页。解析完成后，不需要先导出文件，在手机、iPad 或电脑浏览器里即可直接查看：

- 保单结构总览；
- 保障责任汇总；
- 每位家庭成员的保障卡片；
- 家庭成员 × 六大险种矩阵；
- 未来 12 个月缴费表；
- 按险种折叠的 Excel 式保单明细表。

PDF、长图和加密 HTML 继续使用 v0.1.3 的同款表格结构。AI 解读、产品推荐和个性化建议仍然关闭，基础识别与呈现完全不依赖 AI。

服务器无论是 v0.1.0、v0.1.1、v0.1.2 还是 v0.1.3，都可以直接升级到 v0.1.4。

## 1. 在服务器备份数据库

```bash
cd /opt/policy-review
mkdir -p ~/policy-review-backups
BACKUP=~/policy-review-backups/policy-review-before-0.1.4-$(date +%Y%m%d-%H%M%S).dump
sudo docker compose --env-file .env.production exec -T postgres pg_dump -U policy_review -Fc policy_review > "$BACKUP"
ls -lh "$BACKUP"
```

确认备份文件大小不是 `0`。

## 2. 在 Windows PowerShell 上传文件

```powershell
scp "D:\保单检视\release\policy-review-v0.1.4-source.zip" YOUR_SSH_USER@YOUR_SERVER_IP:/tmp/
scp "D:\保单检视\release\SHA256SUMS.txt" YOUR_SSH_USER@YOUR_SERVER_IP:/tmp/
```

出现密码提示后输入服务器账号 `YOUR_SSH_USER` 的密码。

## 3. 在服务器校验升级包

```bash
cd /tmp
sha256sum -c SHA256SUMS.txt
```

必须显示：

```text
policy-review-v0.1.4-source.zip: OK
```

## 4. 覆盖程序并重新启动

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production stop api worker web caddy
sudo unzip -o /tmp/policy-review-v0.1.4-source.zip -d /opt/policy-review
sudo chown -R "$(id -u):$(id -g)" /opt/policy-review
chmod 600 /opt/policy-review/.env.production
sudo docker compose --env-file .env.production build
sudo docker compose --env-file .env.production run --rm migrate
sudo docker compose --env-file .env.production up -d
sudo docker compose --env-file .env.production ps -a
```

这不会停止或修改 Hermes 的系统 Caddy。

## 5. 检查版本

```bash
curl -fsS https://review.example.com/api/health
```

返回结果必须包含：

```json
"version":"0.1.4"
```

## 6. 手机和电脑加载新界面

- Windows：打开网站后按 `Ctrl+F5`；
- iPhone/iPad：关闭网站的所有旧标签页，再打开 `https://review.example.com`；
- 安装过主屏幕 PWA 且仍显示旧版时，删除旧 PWA 后重新添加。

新界面顶部有“保单结构、家庭成员、缴费计划、保单清单”四个入口。手机上的宽表格可以直接左右滑动；每个险种明细可以点击标题折叠或展开。

如果现有记录的产品名称已经正确，升级后直接查看即可；仍有产品名称错位或“待确认”时，请重新上传原 PDF。

## 7. 出现问题时查看日志

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production logs --since=15m --tail=400 api worker web caddy
```
