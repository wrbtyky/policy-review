# 保单检视系统：零代码部署手册

> 这份文档保留首次部署的通用基线，不代表当前生产运维策略。2026-11-10 已核验的服务器为 v0.6.6，见 [当前实施状态](../IMPLEMENTATION_STATUS.md)。旧 v0.6.4 升级说明不是当前服务器的重新安装指令；有测试数据后不得回退到 v0.6.2。

> **已有服务器请先停在这里核对：** 不重复第 7 节的初始化、生成密钥或安装定时器命令。当前备份入口有退役保护，自动清理未启用，单独批准的一次性 R2 恢复已通过；覆盖现有密码文件可能使旧备份无法解密。应先读 [覆盖核验](BACKUP_SCOPE_AUDIT_ZH.md) 和 [恢复记录](OFFSITE_RECOVERY_0.6.6_ZH.md)，另行确认自动策略。

这份公开手册只使用示例参数，避免把真实基础设施信息提交到 GitHub。开始操作前，将示例值替换成你自己的私密配置：

- 服务器：`YOUR_SERVER_IP`
- 登录账号：`YOUR_SSH_USER`
- 域名：`review.example.com`
- 域名托管：Cloudflare 的 `example.com`
- 项目目录：`/opt/policy-review`
- Hermes 客户目录：`/srv/hermes/customers`
- 服务器公网 80 端口：已由 Hermes 的系统 Caddy 使用

所有命令都可以逐段复制。看到“检查结果正确”以后，再继续下一步。

## 0. 先记住四件事

1. 不要执行 `docker compose down -v`。其中 `-v` 会删除数据库卷。
2. 不要把 `.env.production`、PDF、数据库、备份密码或 Token 上传到 GitHub。
3. 本系统的容器不占用公网 80；它保留 Hermes Caddy，只使用公网 443 和本机 `127.0.0.1:18080`。
4. AI 默认关闭。PDF 解析、人工校对、报告导出和 Hermes 客户归档都不需要 AI。

## 1. 在 Cloudflare 检查二级域名

打开 <https://dash.cloudflare.com/>，进入 `example.com` → `DNS` → `Records`。

应有下面这条记录：

| 项目 | 内容 |
| --- | --- |
| Type | `A` |
| Name | `review` |
| IPv4 address | `YOUR_SERVER_IP` |
| Proxy status | `DNS only`，灰色云朵 |
| TTL | `Auto` |

不要修改 `www`、`@`、MX 邮件记录。Windows PowerShell 检查：

```powershell
nslookup review.example.com
```

结果里出现 `YOUR_SERVER_IP` 即可。首版保持灰色云朵，避免客户 PDF 经过 Cloudflare HTTP 代理。

## 2. 登录服务器并做只读检查

Windows PowerShell：

```powershell
ssh YOUR_SSH_USER@YOUR_SERVER_IP
```

输入密码时屏幕不会显示字符，这是正常现象。登录后执行：

```bash
whoami
echo "$HOME"
sudo ss -lntp | grep -E ':(80|443)\s' || true
```

正确结果：账号是 `YOUR_SSH_USER`，HOME 是 `/home/YOUR_SSH_USER`，80 端口显示 Hermes/Caddy。若 443 已被其他程序占用，先停止部署并查明用途。

## 3. 检查 Docker，缺少时才安装

先执行：

```bash
docker --version
sudo docker compose version
```

两条都有版本号：直接进入第 4 节，不要重复安装。

如果显示 `command not found`，执行：

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo \"$VERSION_CODENAME\") stable" | sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo systemctl enable --now docker
sudo docker run --rm hello-world
```

最后看到 `Hello from Docker!` 即可。

## 4. 先备份当前线上版本

如果 `/opt/policy-review` 已经存在，执行：

```bash
cd /opt/policy-review
sudo install -d -m 0700 /var/backups/policy-review-manual
BACKUP=/var/backups/policy-review-manual/before-v0.6.2-$(date +%Y%m%d-%H%M%S).dump
sudo docker compose --env-file .env.production exec -T postgres \
  pg_dump -U policy_review -d policy_review --format=custom | sudo tee "$BACKUP" >/dev/null
sudo chmod 0600 "$BACKUP"
sudo ls -lh "$BACKUP"
```

看到一个不是 0 字节的 `.dump` 文件再继续。该命令不会停止当前网站。

## 5. 把项目保存到私人 GitHub

这一步在你的 Windows 电脑执行，不是在服务器执行。

### 5.1 安装并登录 GitHub CLI

```powershell
winget install --id GitHub.cli
gh auth login
gh auth status
```

登录时选择 `GitHub.com`、`HTTPS`、`Login with a web browser`。确认 `gh auth status` 显示已登录。

进入项目目录：

```powershell
Set-Location 'D:\保单检视'
git status
```

确认密钥检查通过后创建私人仓库：

```powershell
uv run python scripts/scan_tracked_secrets.py
gh repo create policy-review --private --source . --remote origin
git push -u origin main
git push -u origin agent/v0.6.2-hardening
gh pr create --draft --base main --head agent/v0.6.2-hardening --title "release: policy-review v0.6.2"
```

仓库必须显示 `Private`。如果仓库名已经存在，不要覆盖，先检查 `git remote -v`。等自动检查全部通过后，再在 GitHub 网页中合并这个 Pull Request。

### 5.2 保护 main 分支

GitHub 仓库 → `Settings` → `Rules` → `Rulesets` → `New branch ruleset`：

- Target branch：`main`
- Require a pull request before merging：开启
- Require status checks：选择 CI 的 backend、frontend、supply-chain、containers
- Block force pushes 和 deletions：开启

某些私人仓库套餐不能强制审批时，仍坚持只从功能分支合并，不直接改 `main`。

### 5.3 首次把 v0.6.2 的部署文件送到服务器

GitHub 的镜像部署会使用服务器现有的 `docker-compose.yml` 和运维脚本，因此第一次升级必须先把 v0.6.2 源码安全复制到 `/opt/policy-review`。以后正常发布镜像时不再重复此步骤。

Windows 项目目录执行：

```powershell
git archive --format=zip --output "$env:TEMP\policy-review-v0.6.2-source.zip" HEAD
Get-FileHash "$env:TEMP\policy-review-v0.6.2-source.zip" -Algorithm SHA256
scp "$env:TEMP\policy-review-v0.6.2-source.zip" YOUR_SSH_USER@YOUR_SERVER_IP:/tmp/
```

把 PowerShell 显示的 SHA256 记在纸上。服务器执行：

```bash
cd /tmp
sha256sum policy-review-v0.6.2-source.zip
```

确认两边 SHA256 完全相同，再执行：

```bash
sudo apt-get update
sudo apt-get install -y unzip rsync
rm -rf /tmp/policy-review-v0.6.2
mkdir /tmp/policy-review-v0.6.2
unzip -q /tmp/policy-review-v0.6.2-source.zip -d /tmp/policy-review-v0.6.2
sudo install -d -m 0755 /opt/policy-review
sudo rsync -a --delete \
  --exclude='.env.production' \
  --exclude='.release-current' \
  /tmp/policy-review-v0.6.2/ /opt/policy-review/
sudo chown -R YOUR_SSH_USER:YOUR_SSH_USER /opt/policy-review
rm -rf /tmp/policy-review-v0.6.2 /tmp/policy-review-v0.6.2-source.zip
```

原有 `.env.production` 会保留。`--delete` 只清理旧源码文件，不会删除 Docker 数据库卷或 `/var/backups`。

## 6. 配置生产环境文件

服务器执行：

```bash
cd /opt/policy-review
sudo cp -n .env.production.example .env.production
sudo chmod 600 .env.production
sudo nano .env.production
```

至少替换下面三项：

```text
POSTGRES_PASSWORD=执行 openssl rand -hex 24 得到的值
APP_ADMIN_PASSWORD=执行 openssl rand -hex 16 得到的值
APP_SESSION_SECRET=执行 openssl rand -hex 32 得到的值
```

每个密码都单独生成，不要复用：

```bash
openssl rand -hex 24
openssl rand -hex 16
openssl rand -hex 32
```

同时确认：

```text
APP_DOMAIN=review.example.com
APP_HTTP_BIND=127.0.0.1:18080
APP_ALLOWED_ORIGINS=https://review.example.com
APP_AUTH_DISABLED=false
APP_DATA_RETENTION_DAYS=7
APP_MAX_UPLOAD_CONCURRENCY=2
APP_AI_FEATURE_ENABLED=false
```

保存 nano：按 `Ctrl+O`、回车，再按 `Ctrl+X`。

只检查配置，不启动：

```bash
sudo docker compose --env-file .env.production config --quiet
```

没有输出就是正确。若报变量缺失，回到 `.env.production` 补齐。

## 7. 配置 Cloudflare R2 加密备份

本节仅供**全新、没有既有备份配置或退役保护**的环境，在操作者明确批准排程与保留策略后参考。已有环境不得覆盖配置或重新生成解密密钥。当前生产服务器不执行本节安装命令。

### 7.1 在 Cloudflare 创建存储桶

Cloudflare 控制台 → `R2 Object Storage`：

1. 创建存储桶 `policy-review-backups`；
2. 创建只允许该存储桶读写的 R2 API Token；
3. 记下账户 ID、Access Key ID 和 Secret Access Key；
4. 不要把三个值发到聊天、GitHub或截图里。

### 7.2 在服务器安装 restic

```bash
sudo apt-get update
sudo apt-get install -y restic
restic version
```

### 7.3 填写备份配置

```bash
cd /opt/policy-review
sudo install -d -m 0700 /etc/policy-review
sudo cp ops/backup/backup.env.example /etc/policy-review/backup.env
sudo sh -c 'openssl rand -hex 32 > /etc/policy-review/restic-password'
sudo chmod 600 /etc/policy-review/backup.env /etc/policy-review/restic-password
sudo nano /etc/policy-review/backup.env
```

把 `你的Cloudflare账户ID` 和两项 R2 密钥替换成真实值。其他路径保持不变。

安装定时任务并立即测试：

```bash
sudo bash ops/backup/install-backup.sh
sudo /usr/local/sbin/policy-review-backup --reason first-test
sudo /usr/local/sbin/policy-review-restore-check
```

应依次看到“加密备份完成”和“隔离恢复验证通过”。候选策略目标为七天保留，但恢复验证失败时会保留旧恢复点，因此不能承诺无条件七天内删除；安装不等于真实备份/恢复已经通过。恢复验证只写隔离临时目录，不覆盖生产客户资料。当前生产没有安装此候选工具、没有启用自动删除。

## 8. 配置私人 GHCR 镜像拉取

在 GitHub 创建一个只拥有 `read:packages` 的专用令牌。服务器执行下面命令，用户名换成你的 GitHub 用户名；令牌在提示时粘贴，不要写进命令历史：

```bash
sudo docker login ghcr.io -u 你的GitHub用户名
```

提示 `Password` 时粘贴专用令牌。出现 `Login Succeeded` 即可。登录信息只保存在服务器 root 的 Docker 配置中。

## 9. 安装受限部署账号

Windows PowerShell 生成一把只用于部署的密钥：

```powershell
ssh-keygen -t ed25519 -f "$HOME\.ssh\policy_review_deploy" -C "policy-review-github-actions"
scp "$HOME\.ssh\policy_review_deploy.pub" YOUR_SSH_USER@YOUR_SERVER_IP:/tmp/policy_review_deploy.pub
```

服务器执行：

```bash
cd /opt/policy-review
sudo bash ops/deploy/install-deployer.sh /tmp/policy_review_deploy.pub
rm /tmp/policy_review_deploy.pub
```

该账号不能获得普通终端，只能把符合格式的 GHCR 镜像摘要交给固定部署脚本。

## 10. 给 GitHub Actions 填写部署秘密

GitHub 仓库 → `Settings` → `Secrets and variables` → `Actions`，添加：

| 名称 | 内容 |
| --- | --- |
| `DEPLOY_HOST` | `YOUR_SERVER_IP` |
| `DEPLOY_SSH_USER` | `policydeploy` |
| `DEPLOY_SSH_PRIVATE_KEY` | Windows 文件 `~/.ssh/policy_review_deploy` 的完整内容 |
| `DEPLOY_HOST_KEY` | 经过核对的服务器 SSH host key 行 |
| `PRODUCTION_HEALTHCHECK_URL` | 完整健康检查地址，例如 `https://review.example.com/api/health/ready` |

获取 host key 前先在服务器执行 `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` 记下指纹，再在 Windows 执行：

```powershell
ssh-keyscan -t ed25519 YOUR_SERVER_IP
```

核对指纹一致后，才把 `ssh-keyscan` 输出的整行填入 `DEPLOY_HOST_KEY`。

## 11. 发布 v0.6.2 镜像

先确保 GitHub CI 全部绿色，然后在 Windows 项目目录执行：

```powershell
git switch main
git pull --ff-only
git tag -a v0.6.2 -m "policy-review v0.6.2"
git push origin v0.6.2
```

GitHub 的 `Actions` → `Release images` 会测试并发布两个私人 GHCR 镜像，同时生成包含提交 SHA、镜像摘要和 SBOM 的 Release。

不要使用 `latest`，也不要自己改 Release 里的镜像摘要。

## 12. 手动批准并部署

GitHub → `Actions` → `Deploy production` → `Run workflow`：

1. 输入 `v0.6.2`；
2. 点击绿色 `Run workflow`；
3. 等待所有步骤变绿。

部署脚本会自动执行：磁盘检查 → 加密备份 → 数据库迁移 → 按 sha256 拉取镜像 → 启动 → 健康检查。失败时会回到上一组镜像；数据库迁移只做向后兼容添加，旧容器仍可运行。

## 13. 部署后验收

服务器执行：

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production ps
curl -fsS https://review.example.com/api/health/live
curl -fsS https://review.example.com/api/health/ready
sudo docker compose --env-file .env.production logs --tail=100 api worker
```

应看到：

- API、Worker、Web、PostgreSQL、Caddy 均为运行或健康状态；
- `/live` 返回 `{"status":"ok"}`；
- `/ready` 返回 `status=ok`，数据库、迁移、临时盘和 Worker 均为 `ok`；
- 日志中没有循环报错。

再用手机访问 <https://review.example.com>，完成：登录 → 同意三项声明 → 上传测试 PDF → 输入 PDF 密码 → 人工校对 → 导出。

## 14. 开启 Hermes 客户归档（可选）

基础系统验收通过后才开启。编辑 `.env.production`：

```text
APP_INTEGRATION_ENABLED=true
HERMES_BASE_URL=http://host.docker.internal:8788
HERMES_CRM_SERVICE_TOKEN=单独执行 openssl rand -hex 32 得到的值
HERMES_CUSTOMERS_HOST_DIR=/srv/hermes/customers
HERMES_BRIDGE_UID=1000
HERMES_BRIDGE_GID=1000
```

同一个 `HERMES_CRM_SERVICE_TOKEN` 还要配置给私有 Bridge。它不能复用 Hermes 模型网关的 Token。姓名只用于列出候选客户，重名时必须人工核对；未确认前不会写入。

详细说明见 [Hermes 集成说明](HERMES_INTEGRATION_ZH.md)。

## 15. 常用维护命令

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production ps
sudo docker compose --env-file .env.production logs --tail=200 api
sudo docker compose --env-file .env.production logs --tail=200 worker
sudo /usr/local/sbin/policy-review-backup --reason manual
sudo /usr/local/sbin/policy-review-restore-check
```

查看当前部署的不可变镜像：

```bash
sudo cat /opt/policy-review/.release-current
```

## 16. 出错时怎么做

### 网页能打开，但 ready 返回 503

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production logs --tail=200 migrate api worker
```

不要反复重启。把不含密码和 Token 的错误部分保存下来再排查。

### 443 端口被占用

```bash
sudo ss -lntp | grep ':443 '
```

不要随意停止未知程序。确认占用者后再决定是否与系统 Caddy合并入口。

### 新版本自动回滚

先看 GitHub `Deploy production` 日志，再看：

```bash
sudo cat /opt/policy-review/.release-current
sudo docker compose --env-file /opt/policy-review/.env.production ps
```

上一版本仍健康时不要手工覆盖数据库。部署前的 restic 快照已保留。

### 需要人工恢复数据库

先停止写入并创建当前状态备份。只把 restic 快照恢复到隔离目录，核对 `SHA256SUMS` 和 `pg_restore --list` 后，再制定正式恢复窗口。不要直接把月度验证目录覆盖到 `/opt` 或客户目录。

恢复前必须盘点删除墓碑覆盖范围。旧备份工具设计包含 `deletion-tombstones.json`，但不能仅凭版本号断言某个实际快照已包含最新墓碑。当前一次性备份不等于已有持续更新的独立墓碑账本；若没有覆盖备份之后所有删除操作的可靠账本，应停止对外开放，先人工核清，不能直接拿模糊的“最新快照”替代。只有获得并验证了适用的最新账本，才可在明确批准的维护窗口中、恢复旧数据库后且重新开放网页前执行：

```bash
cd /opt/policy-review
cat /安全隔离目录/deletion-tombstones.json | \
  sudo docker compose --env-file .env.production run --rm -T api \
  python -m app.tombstone_ledger replay
```

看到 `deletedCustomers` 和 `tombstones` 统计后才能重新启动服务。这个步骤会再次删除旧备份中已经被客户主动删除的资料，防止“恢复备份”把它们复活。正式数据库恢复属于破坏性操作，必须另开维护窗口，不要仅凭一条聊天命令直接执行。

## 17. 完成检查表

- [ ] `review.example.com` 指向 `YOUR_SERVER_IP`
- [ ] 80 仍由 Hermes Caddy 使用，保单系统没有抢占
- [ ] `.env.production` 权限为 `600`
- [ ] AI 默认关闭
- [ ] 后端与前端 CI 全绿
- [ ] Gitleaks 和 Trivy 扫描通过
- [ ] GHCR 使用 sha256 摘要部署
- [ ] 本机与 R2 加密备份成功
- [ ] 隔离恢复验证成功
- [ ] `/api/health/live` 和 `/api/health/ready` 正常
- [ ] 手机、iPad、桌面都完成一次测试报告导出
