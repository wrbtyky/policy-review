# v0.6.3 傻瓜式升级与朋友测试

这份说明给没有代码经验的操作人使用。当前代码还未正式发布时，请先不要在服务器执行下面的“正式升级”部分；等 GitHub 中出现 v0.6.3 Release 和固定镜像摘要后再操作。

## 一、升级前先知道三件事

1. v0.6.3 会自动把现在已有的客户资料归到管理员账号，不需要重新导入。
2. 朋友账号默认只能解析、核对和导出，完全不会连接你的 Hermes。
3. `0004_multi_account` 迁移完成后，不能只把应用镜像退回 v0.6.2；旧版不会填写账号归属。只有尚无测试账号和测试数据时，维护人员才能把数据库、源码和镜像一起恢复到升级前备份。一旦朋友开始产生数据，任何形式都不能回退到 v0.6.2。

## 二、正式升级

### 第 1 步：登录服务器

在 Windows PowerShell 中执行：

```powershell
ssh YOUR_SSH_USER@YOUR_SERVER_IP
```

出现密码提示时输入服务器密码。密码不会显示，这是正常现象。

### 第 2 步：进入项目目录并确认旧版正常

```bash
cd /opt/policy-review
curl -fsS https://review.example.com/api/health
sudo docker compose --env-file .env.production ps
```

健康接口应返回 `status` 为 `ok`。如果旧版此时已经不正常，先不要升级。

### 第 3 步：做一次数据库备份

```bash
BACKUP_DIR=/var/backups/policy-review-manual/before-v0.6.3-$(date +%Y%m%d-%H%M%S)
sudo install -d -m 700 "$BACKUP_DIR"
sudo docker compose --env-file .env.production exec -T postgres \
  pg_dump -U policy_review -Fc policy_review \
  | sudo tee "$BACKUP_DIR/postgres.dump" >/dev/null
sudo chmod 600 "$BACKUP_DIR/postgres.dump"
echo "$BACKUP_DIR"
```

记下最后显示的备份目录。

### 第 4 步：检查生产配置

打开配置：

```bash
sudo nano /opt/policy-review/.env.production
```

确认存在下面一行；没有就加在 Hermes 配置附近：

```text
HERMES_ACCOUNT_CONNECTORS_JSON={}
```

这表示朋友账号默认没有 Hermes。按 `Ctrl+O`、回车保存，再按 `Ctrl+X` 退出。

不要修改现有的管理员密码、会话密钥、数据库密码和 Hermes Token。

### 第 5 步：下载并核对 v0.6.3 源码包

在 Windows 浏览器打开 GitHub 的 v0.6.3 Release，下载下面两个文件到“下载”目录：

- `policy-review-v0.6.3-source.zip`
- `policy-review-v0.6.3-source.zip.sha256`

在 Windows PowerShell 上传到服务器：

```powershell
scp "$HOME\Downloads\policy-review-v0.6.3-source.zip" YOUR_SSH_USER@YOUR_SERVER_IP:/tmp/
scp "$HOME\Downloads\policy-review-v0.6.3-source.zip.sha256" YOUR_SSH_USER@YOUR_SERVER_IP:/tmp/
```

回到服务器终端核对文件。必须显示 `OK` 才能继续：

```bash
cd /tmp
sha256sum -c policy-review-v0.6.3-source.zip.sha256
```

### 第 6 步：安装源码文件，同时保留生产密码

下面的命令只覆盖 GitHub 中的程序文件。仓库本身不包含 `.env.production`，因此现有生产密码和令牌不会被源码包替换：

```bash
cd /opt/policy-review
sudo unzip -q -o /tmp/policy-review-v0.6.3-source.zip -d /opt/policy-review
sudo chown -R "$(id -u):$(id -g)" /opt/policy-review
sudo chmod 600 /opt/policy-review/.env.production
sudo install -o root -g root -m 0755 \
  /opt/policy-review/ops/deploy/policy-review-deploy \
  /usr/local/sbin/policy-review-deploy
grep -n 'version = "0.6.3"' pyproject.toml
```

最后一条必须显示 `version = "0.6.3"`。如果没有显示，先停止，不要运行迁移。

### 第 7 步：写入固定镜像摘要

把 Release 页面 `release-manifest.json` 中的 API、Web 镜像完整摘要写入 `.env.production`：

```text
POLICY_REVIEW_API_IMAGE=ghcr.io/YOUR_GITHUB_USER/policy-review-api@sha256:完整摘要
POLICY_REVIEW_WEB_IMAGE=ghcr.io/YOUR_GITHUB_USER/policy-review-web@sha256:完整摘要
```

绝对不要填写 `latest`。

### 第 8 步：检查、迁移并启动

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production config --quiet
sudo docker compose --env-file .env.production pull api worker web
sudo docker compose --env-file .env.production run --rm migrate
sudo docker compose --env-file .env.production up -d --remove-orphans
```

### 第 9 步：验收

```bash
curl -fsS https://review.example.com/api/health
curl -fsS https://review.example.com/api/health/ready
sudo docker compose --env-file .env.production ps
```

第一条应显示版本 `0.6.3`，第二条应返回就绪，所有长期容器应为运行或健康状态。

## 三、邀请朋友测试

1. 用管理员账号登录网页。
2. 点击右上角“账号设置”。
3. 在“邀请备注”填写朋友称呼。
4. 点击“生成 7 天一次性邀请链接”。
5. 点击“复制链接”，私下发给对应朋友。
6. 朋友打开链接，设置账号名、显示姓名和至少 12 位密码。
7. 注册成功后，朋友必须复制并安全保存只显示一次的“本人恢复密钥”，再继续使用系统。恢复密钥不要发给管理员。

邀请链接只能使用一次。不要把链接发到群里或公开网页。

管理员可以在同一页面停用账号、重新启用账号、生成一次性密码重置链接或删除账号。密码重置还必须由朋友输入本人恢复密钥，管理员单独拿到重置链接不能登录朋友账号。管理员看到的是账号状态和客户数量，不会直接看到朋友的报告正文。

## 四、朋友账号的 Hermes 为什么默认看不到

这是安全设计，不是故障。没有单独绑定 Hermes 的账号：

- 页面底部不显示 Hermes 导入模块；
- 直接调用接口也不会使用管理员的默认 Hermes；
- 朋友的任何报告都不会进入你的客户资料库。

朋友只测试 PDF 解析、核对和导出时，不需要做任何 Hermes 配置。

## 五、给某个账号连接其自己的 Hermes（可选）

这一步要求对方已经部署兼容的 Hermes CRM Bridge，并提供独立 HTTPS 地址和独立服务令牌。不同账号不能复用同一个 Bridge 地址，也不能复用服务令牌；仅给同一 Hermes 换一枚令牌不算独立连接。一个连接只能分给一个账号。

先在对方服务器验证：

```bash
curl -fsS https://FRIEND_HERMES_BRIDGE/health
```

然后在本服务器生成或取得至少 32 字符的独立令牌，把生产配置中的 JSON 改成一行完整 JSON，例如：

```text
HERMES_ACCOUNT_CONNECTORS_JSON={"friend-a":{"base_url":"https://FRIEND_HERMES_BRIDGE","service_token":"至少32字符的独立令牌"}}
```

保存后重启 API 和 Worker：

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production config --quiet
sudo docker compose --env-file .env.production up -d --force-recreate api worker
```

管理员重新打开“账号设置”，在对应朋友账号的“独立 Hermes”下拉框中选择 `friend-a`。同一个名称不能再分给其他账号。

不要把管理员的 `default` 连接分给朋友；系统后端也会拒绝这种操作。

## 六、出现问题怎么办

- 朋友看不到 Hermes：先确认这是预期的默认状态；只有独立连接分配成功后才会显示。
- 邀请链接失效：管理员重新生成一个，旧链接不再使用。
- 忘记密码：管理员为已启用账号生成密码重置链接，朋友打开链接后同时输入注册时保存的本人恢复密钥和新密码。
- 恢复密钥也遗失：出于隔离要求，管理员不能绕过恢复密钥。只能删除旧账号及其资料，再重新邀请创建账号。
- 账号停用后不能重置：先重新启用，再生成重置链接。
- 删除一直显示处理中：不要重新注册同名账号，先查看 Worker 日志：

```bash
sudo docker compose --env-file .env.production logs --tail=150 worker
```

如果升级后健康检查失败，不要单独启动 v0.6.2 镜像。自动部署会保留 v0.6.3 容器和升级前备份，请先查看日志并继续修复 v0.6.3。只有确认从未创建测试账号、也没有测试者数据时，维护人员才能安排“数据库、源码、镜像”三者一起恢复。

如果已经有朋友数据，任何故障都不得恢复或回退到 v0.6.2。保留现场并继续修复 v0.6.3 或更高版本。
