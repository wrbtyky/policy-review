# 保单检视系统：SelfEve 服务器专用部署说明

这份说明已经按你的服务器和域名填写好，面向没有代码经验的使用者。当前采用：

- 一台全新的 Ubuntu 22.04 或 Ubuntu 24.04 云服务器；
- 服务器地址：`43.162.107.129`；
- 登录账号：`ubuntu`，SSH 会在连接时让你自己输入密码；
- Cloudflare 域名区域：`selfeve.com`；
- 保单检视专用地址：`review.selfeve.com`；
- 你在 Windows 电脑上拿到了源码部署包；
- 先部署“独立服务器版”，暂时不接 Hermes，也不开 AI。

请从头到尾按顺序操作。每完成一步再进入下一步，不要跳步。

## 一、开始前先记住 6 条规则

1. 本文已经写入你的服务器 IP、账号和专用域名，不需要再替换这些内容。
2. SSH 密码只在连接时由你输入，本文、配置模板和部署包都不会保存服务器密码。
3. 密码、`.env.production`、数据库备份和客户 PDF 都不能发给别人，也不要截图发到群里。
4. 任何报错都不要执行 `docker compose down -v`，其中 `-v` 可能删除数据库。
5. 第一次部署成功前，不要上传真实客户 PDF；先用测试资料检查登录和 HTTPS。
6. 现有 Hermes 的系统 Caddy 已占用 80；不要修改 `/etc/caddy/Caddyfile`。保单系统只使用公网 443，启动前必须确认 443 空闲。

## 二、准备好这 5 项信息

先在纸上或密码管理器里记录：

| 项目 | 示例 | 你的实际内容 |
| --- | --- | --- |
| 服务器公网 IP | `43.162.107.129` | 已填写 |
| SSH 用户名 | `ubuntu` | 已填写 |
| SSH 密码 | 连接时由你输入 | 不写入文档 |
| Cloudflare 域名区域 | `selfeve.com` | 已确定 |
| 系统访问域名 | `review.selfeve.com` | 待添加 DNS 记录 |
| 部署包 | `policy-review-v0.4.0-source.zip` | 已提供 |

服务器建议至少具备：2 核 CPU、4 GB 内存、30 GB 可用磁盘。正式存放客户资料前，请在云厂商控制台确认系统盘或数据盘已经启用静态加密。

## 三、设置域名和云服务器防火墙

### 第 1 步：在 Cloudflare 添加专用子域名

`www.selfeve.com` 本身已经是 `selfeve.com` 的一个子域名。为了不影响现在或将来的官网，我们另外创建 `review.selfeve.com`，专门用于保单检视。

1. 打开 [Cloudflare 控制台](https://dash.cloudflare.com/)并登录；
2. 在网站列表中点击 `selfeve.com`，不是点击或新建 `www.selfeve.com`；
3. 左侧点击 `DNS`，再点击 `Records`；
4. 点击 `Add record`；
5. 按下面的表格填写；
6. 点击 `Save`。

| 设置项 | 填写内容 |
| --- | --- |
| 记录类型 | `A` |
| Name/名称 | `review` |
| IPv4 address/内容 | `43.162.107.129` |
| Proxy status/代理状态 | `DNS only`，灰色云朵 |
| TTL | `Auto` |

如果已经存在名称为 `review` 的记录，不要重复添加，先核对原记录用途；确认无其他用途后再编辑成上面的内容。不要修改 `www`、`@`、邮件 MX 或其他已有记录。

这里建议保持灰色云朵 `DNS only`：客户 PDF 会直接通过 HTTPS 进入你的服务器，不经过 Cloudflare HTTP 代理，数据处理边界更简单。DNS only 会公开服务器 IP，这是明确权衡；后续若要启用橙色云朵，必须先完成隐私、安全和上传限制评估。

服务器没有配置 IPv6 时，不要给 `review` 添加 AAAA 记录；错误的 AAAA 记录可能导致部分设备访问失败。

在 Windows PowerShell 中检查：

```powershell
nslookup review.selfeve.com
```

输出中的 Address 应该包含 `43.162.107.129`。若不是，先等待 DNS 生效，不要继续启动网站。

### 可选：以后如果要开启 Cloudflare 橙色云朵

首版先不要开启。将来确实需要 Cloudflare 代理时，应先确认 Caddy 已经为 `review.selfeve.com` 取得有效证书，再到 Cloudflare 的 `SSL/TLS` → `Overview` 选择 `Full (strict)`，然后把 DNS 记录改为 `Proxied`。不要使用 `Flexible`。启用后，客户上传内容会经过 Cloudflare，必须重新确认数据合规和服务套餐的上传限制。

### 第 2 步：开放必要端口

在云厂商的“安全组”“防火墙”或“入站规则”中开放：

| 端口 | 协议 | 来源 | 用途 |
| --- | --- | --- | --- |
| 22 | TCP | 最好只允许你当前的公网 IP | 远程管理服务器 |
| 80 | TCP | 所有人 | 已由 Hermes 的系统 Caddy 使用，保持现状 |
| 443 | TCP | 所有人 | 保单检视 HTTPS 和证书 TLS-ALPN 验证 |

不要开放 PostgreSQL、Redis、API 或 `18080`。本项目新增的公网监听只有 443；`18080` 只绑定 `127.0.0.1`，用于容器内部 HTTP 监听，不对公网开放。

## 四、登录服务器并确认系统

在 Windows PowerShell 中执行：

```powershell
ssh ubuntu@43.162.107.129
```

第一次连接可能询问是否继续，确认显示的是 `43.162.107.129` 后输入 `yes`。随后由你自己输入服务器密码；输入密码时屏幕不会显示字符，这是正常现象，密码不会被写进本文或部署包。

登录后执行：

```bash
whoami
cat /etc/os-release
```

确认输出中有 `Ubuntu`，版本是 22.04 或 24.04。如果不是 Ubuntu，先停止操作，不要硬套下面的命令。

### 核对现有 Hermes 和空闲端口

根据已经提供的服务器输出，当前结构已经确认：

- `/etc/caddy/Caddyfile` 由 `acli hermes webui` 自动管理，明确禁止手工修改；
- 系统 Caddy 占用公网 80，并配置在 16926 提供 Hermes HTTPS；
- 公网 443 没有显示监听；
- Docker 尚未安装。

不要停止系统 Caddy，也不要修改 `/etc/caddy/Caddyfile`。再次执行：

```bash
sudo ss -lntp | grep -E ':(443|18080)\s'
```

- 如果没有任何输出：443 和本机 18080 都空闲，可以继续；
- 如果有任何输出：立即停止并保存输出，不要关闭占用端口的程序。

本方案不会把保单系统写进 acli 管理的 Caddyfile。Docker 内的新 Caddy 使用公网 443；其内部 80 映射到 `127.0.0.1:18080`，因此不会与 Hermes 的公网 80 冲突。

## 五、安装 Docker 和 Docker Compose

下面的安装方式来自 Docker 官方 Ubuntu 软件源。请整块复制执行。

### 第 1 步：安装基础工具

```bash
sudo apt update
sudo apt install -y ca-certificates curl unzip openssl
```

看到命令结束并重新出现输入提示符，表示完成。

### 第 2 步：添加 Docker 官方软件源

```bash
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc

sudo tee /etc/apt/sources.list.d/docker.sources > /dev/null <<EOF
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: $(. /etc/os-release && echo "${UBUNTU_CODENAME:-$VERSION_CODENAME}")
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
EOF

sudo apt update
```

### 第 3 步：安装并启动 Docker

```bash
sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo systemctl enable --now docker
```

### 第 4 步：验证 Docker

```bash
sudo docker run --rm hello-world
sudo docker compose version
```

第一条命令看到 `Hello from Docker!`，第二条看到 Docker Compose 版本号，就可以继续。

## 六、把部署包上传到服务器

这一步在你自己的 Windows 电脑上操作，不是在服务器里操作。

打开一个新的 Windows PowerShell 窗口。保留刚才的服务器窗口不要关闭。

### 使用密码登录服务器时

```powershell
scp "D:\保单检视\release\policy-review-v0.4.0-source.zip" ubuntu@43.162.107.129:/tmp/
scp "D:\保单检视\release\SHA256SUMS.txt" ubuntu@43.162.107.129:/tmp/
```

### 使用密钥文件登录服务器时

```powershell
scp -i "C:\你的密钥目录\server.pem" "D:\保单检视\release\policy-review-v0.4.0-source.zip" ubuntu@43.162.107.129:/tmp/
scp -i "C:\你的密钥目录\server.pem" "D:\保单检视\release\SHA256SUMS.txt" ubuntu@43.162.107.129:/tmp/
```

两种方式选择一种即可。你的账号和 IP 已经填好；使用密钥方式时只需替换密钥路径。使用密码方式时，PowerShell 会让你自己输入服务器密码。

## 七、校验并解压部署包

回到已经登录服务器的窗口，执行：

```bash
cd /tmp
sha256sum -c SHA256SUMS.txt
```

必须看到：

```text
policy-review-v0.4.0-source.zip: OK
```

如果显示 `FAILED`，不要继续，重新上传文件。

校验成功后执行：

```bash
sudo mkdir -p /opt/policy-review
sudo unzip -o /tmp/policy-review-v0.4.0-source.zip -d /opt/policy-review
sudo chown -R "$(id -u):$(id -g)" /opt/policy-review
cd /opt/policy-review
pwd
```

最后一条命令应输出：

```text
/opt/policy-review
```

从这一步开始，后面的服务器命令都要先确认自己位于 `/opt/policy-review`。

## 八、生成 3 个密码并保存

依次执行下面三条命令。每条都会生成一串随机字符：

```bash
openssl rand -hex 24
openssl rand -hex 16
openssl rand -hex 32
```

把三串字符保存进密码管理器，并分别标记：

1. 第一串：`POSTGRES_PASSWORD`，数据库内部密码；
2. 第二串：`APP_ADMIN_PASSWORD`，你登录网页时使用；
3. 第三串：`APP_SESSION_SECRET`，系统内部会话密钥，不用于登录。

不要把三串字符设成一样。数据库密码请保持为上面命令生成的十六进制字符，不要自行加入 `@`、`:`、`/`、`#` 等符号。

## 九、填写生产配置

先复制配置模板：

```bash
cd /opt/policy-review
cp .env.production.example .env.production
nano .env.production
```

在编辑器中修改以下内容：

```dotenv
APP_DOMAIN=review.selfeve.com
APP_HTTP_BIND=127.0.0.1:18080
POSTGRES_PASSWORD=第一串随机字符
APP_ENV=production
APP_ALLOWED_ORIGINS=https://review.selfeve.com
APP_AUTH_DISABLED=false
APP_ADMIN_USERNAME=admin
APP_ADMIN_PASSWORD=第二串随机字符
APP_SESSION_SECRET=第三串随机字符
APP_TOTP_SECRET=
```

注意：

- `APP_DOMAIN` 只写域名，不写 `https://`，末尾不加 `/`；
- `APP_HTTP_BIND=127.0.0.1:18080` 保持不变，它用于避开 Hermes 已占用的公网 80；
- `APP_ALLOWED_ORIGINS` 必须写 `https://` 加同一个域名，末尾不加 `/`；
- 首次部署让 `APP_TOTP_SECRET` 保持空白，避免把自己锁在系统外；
- `APP_INTEGRATION_ENABLED=false` 保持不变；
- `APP_AI_FEATURE_ENABLED=false` 保持不变；
- `OPENAI_API_KEY` 和 Hermes 相关项目全部留空；
- 不要修改已经锁定的模型名称和推理等级。

在 nano 中保存：按 `Ctrl+O`，按回车确认文件名，再按 `Ctrl+X` 退出。

限制配置文件只能由当前用户读取：

```bash
chmod 600 .env.production
```

检查是否还遗留模板内容：

```bash
grep -n 'replace-with' .env.production
```

正确情况下，这条命令不应输出任何内容。如果有输出，重新执行 `nano .env.production` 修改。

## 十、检查配置并启动系统

### 第 1 步：只检查配置，不启动

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production config --quiet
```

没有输出并回到提示符，表示配置格式通过。若提示 `POSTGRES_PASSWORD is required`，说明密码没有正确写进 `.env.production`。

### 第 2 步：构建程序

```bash
sudo docker compose --env-file .env.production build
```

第一次通常需要几分钟，会下载镜像并编译前后端。只要仍在出现新内容，就继续等待，不要关闭窗口。

### 第 3 步：后台启动

```bash
sudo docker compose --env-file .env.production up -d
```

### 第 4 步：查看所有容器状态

```bash
sudo docker compose --env-file .env.production ps -a
```

正常状态：

- `postgres`、`redis`、`api`、`worker`、`web`、`caddy` 显示 `Up` 或 `running`；
- `migrate` 显示 `Exited (0)` 是正常的，它只负责升级数据库，执行成功后就会退出；
- 如果 `migrate` 是 `Exited (1)`，不要继续使用，查看后面的“常见问题”。

检查数据库迁移日志：

```bash
sudo docker compose --env-file .env.production logs --tail=100 migrate
```

## 十一、检查 HTTPS 和网页

先在服务器中执行（域名已经替你填写好）：

```bash
curl -fsS https://review.selfeve.com/api/health
```

首次启动时 Caddy 需要自动申请 HTTPS 证书，可能要等待 1—3 分钟。如果第一次执行失败，先等待 60 秒再试一次；仍失败再查看“常见问题”。

本服务器的公网 80 由 Hermes 使用，所以保单系统会通过公网 443 的 TLS-ALPN 完成证书验证。打开系统时必须输入完整地址 `https://review.selfeve.com`；不要只输入域名或使用 `http://`，因为公网 80 不由保单系统负责跳转。

正常会看到类似：

```json
{"status":"ok","version":"0.4.0","ai":{"enabled":false,"entitlements":[]},"integration":{"enabled":false},"retention":{"days":7}}
```

然后在手机或电脑浏览器打开：

```text
https://review.selfeve.com
```

使用以下信息登录：

- 用户名：`.env.production` 中的 `APP_ADMIN_USERNAME`；
- 密码：你保存的第二串 `APP_ADMIN_PASSWORD`。

浏览器地址栏必须出现 HTTPS 小锁或安全标志。确认能登录后，先用测试 PDF 完成一次上传、解析、确认和导出，再使用真实客户资料。

部署完成后，程序运行在云服务器上。你可以关闭 Windows 电脑和 Codex，不会影响服务器继续运行。

## 十二、以后最常用的 6 条命令

每次先进入项目目录：

```bash
cd /opt/policy-review
```

查看状态：

```bash
sudo docker compose --env-file .env.production ps -a
```

查看最近日志：

```bash
sudo docker compose --env-file .env.production logs --tail=200
```

只看 API 日志：

```bash
sudo docker compose --env-file .env.production logs --tail=200 api
```

重启程序：

```bash
sudo docker compose --env-file .env.production restart
```

停止程序但保留全部数据：

```bash
sudo docker compose --env-file .env.production stop
```

重新启动：

```bash
sudo docker compose --env-file .env.production start
```

## 十三、备份数据库

备份只包含结构化客户和保单数据，不包含原 PDF。每次升级前必须备份。服务器上的备份也可能包含客户资料，因此最多保留 7 天；下载到个人电脑或其他位置的副本不受系统自动清理，保密和删除责任由操作人承担。

服务器磁盘和备份保存位置必须启用加密。执行：

```bash
cd /opt/policy-review
mkdir -p ~/policy-review-backups
BACKUP=~/policy-review-backups/policy-review-$(date +%Y%m%d-%H%M%S).dump
sudo docker compose --env-file .env.production exec -T postgres pg_dump -U policy_review -Fc policy_review > "$BACKUP"
ls -lh "$BACKUP"
sha256sum "$BACKUP"
```

确认文件大小不是 0。然后通过 `scp` 把备份下载到启用了 BitLocker 或其他磁盘加密的电脑，并再复制一份到受控的加密备份位置。不要把数据库备份放在普通网盘共享目录。

查看备份文件名：

```bash
ls -lh ~/policy-review-backups
```

首次部署时再执行下面这段，为服务器备份增加每天自动清理规则：

```bash
(crontab -l 2>/dev/null; echo "20 3 * * * find \"\$HOME/policy-review-backups\" -type f -name 'policy-review-*.dump' -mtime +6 -delete") | sort -u | crontab -
crontab -l
```

如果云服务商启用了整机快照或云硬盘备份，也必须把快照保留期设置为不超过 7 天。

## 十四、恢复数据库

恢复会覆盖当前数据库。没有把握时先停止操作并寻求协助。

1. 先把备份文件上传到服务器；
2. 确认文件校验值和来源正确；
3. 执行以下命令，把 `/备份文件实际路径.dump` 换成真实路径：

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production stop api worker
sudo docker compose --env-file .env.production exec -T postgres pg_restore -U policy_review -d policy_review --clean --if-exists < /备份文件实际路径.dump
sudo docker compose --env-file .env.production run --rm migrate
sudo docker compose --env-file .env.production up -d
sudo docker compose --env-file .env.production ps -a
```

恢复后重新登录，抽查客户数量、保单数量和最近一份报告。

## 十五、以后收到新版部署包时如何升级

不要直接覆盖运行中的系统。按下面顺序操作：

1. 按“第十三章”完成数据库备份并下载到安全位置；
2. 把新版 ZIP 和新版 `SHA256SUMS.txt` 上传到服务器 `/tmp`；
3. 在 `/tmp` 执行 `sha256sum -c SHA256SUMS.txt`，必须显示 `OK`；
4. 停止会读写业务数据的服务；
5. 解压新版、重新构建、执行迁移并启动。

示例命令如下，ZIP 文件名要换成实际新版文件名：

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production stop api worker web caddy

sudo unzip -o /tmp/新版部署包.zip -d /opt/policy-review
sudo chown -R "$(id -u):$(id -g)" /opt/policy-review
chmod 600 /opt/policy-review/.env.production

cd /opt/policy-review
sudo docker compose --env-file .env.production build
sudo docker compose --env-file .env.production run --rm migrate
sudo docker compose --env-file .env.production up -d
sudo docker compose --env-file .env.production ps -a
```

升级包不会包含你的 `.env.production`，因此正常情况下不会覆盖密码配置。若迁移失败，保留现场和日志，不要删除数据卷，也不要手工执行 `alembic stamp`。

## 十六、常见问题排查

### 问题 1：`ssh` 连接超时

检查：

- IP 是否正确；
- 云服务器是否正在运行；
- 安全组是否开放 TCP 22；
- SSH 来源限制是否包含你当前的公网 IP。

### 问题 2：域名打不开或 HTTPS 证书失败

执行：

```bash
nslookup review.selfeve.com
sudo docker compose --env-file /opt/policy-review/.env.production -f /opt/policy-review/docker-compose.yml logs --tail=200 caddy
sudo ss -lntp | grep -E ':(80|443|18080|16926)\s'
```

重点检查：

- DNS 的 A 记录是否指向服务器公网 IP；
- 443 是否在云安全组开放；
- 是否存在错误的 AAAA 记录；
- Docker Caddy 是否占用公网 443，系统 Caddy 是否仍正常占用 80/16926；
- `.env.production` 中 `APP_DOMAIN` 是否写成了纯域名。

### 问题 3：`migrate` 显示 `Exited (1)`

执行：

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production logs --tail=200 migrate postgres
```

不要删除 `postgres-data`，不要运行 `down -v`。把完整错误信息保存下来再处理。

### 问题 4：API 或 Worker 不断重启

执行：

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production logs --tail=200 api worker
```

常见原因是生产密码仍为模板值、会话密钥太短、域名配置不一致，或数据库迁移没有成功。

### 问题 5：忘记管理员密码

不要直接改数据库。先停止 API，在 `.env.production` 中设置新的强密码，然后启动 API：

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production stop api
nano .env.production
chmod 600 .env.production
sudo docker compose --env-file .env.production up -d api
```

不要随意修改 `POSTGRES_PASSWORD`。数据库已经初始化后，只修改配置文件中的数据库密码会导致 API 无法连接数据库。

## 十七、绝对不要执行的命令

除非已经有经过验证的备份，并且明确知道后果，否则不要执行：

```text
docker compose down -v
docker volume rm ...
rm -rf /var/lib/docker
alembic stamp ...
```

这些操作可能删除数据库、破坏升级记录或让系统无法恢复。

## 十八、部署完成检查表

全部打勾才算部署完成：

- [ ] 域名 A 记录指向正确服务器 IP；
- [ ] 云安全组保持必要的 22、80、443；没有开放 18080、数据库或 Redis；
- [ ] `/etc/caddy/Caddyfile` 未被修改，Hermes 的系统 Caddy 仍在运行；
- [ ] 启动前 443 和 18080 均为空闲，启动后 Docker Caddy 占用 443；
- [ ] 服务器磁盘启用了静态加密；
- [ ] `sha256sum -c SHA256SUMS.txt` 显示 `OK`；
- [ ] `.env.production` 权限是 600；
- [ ] AI 和 Hermes 集成保持关闭；
- [ ] `migrate` 状态是 `Exited (0)`；
- [ ] 其他 6 个服务是 `Up` 或 `running`；
- [ ] `/api/health` 返回 `status: ok`；
- [ ] 浏览器使用 HTTPS，能够正常登录；
- [ ] 测试 PDF 可以解析和导出；
- [ ] 已完成首次数据库备份并保存到加密位置。

## 官方参考

- [Docker Engine 在 Ubuntu 上的官方安装说明](https://docs.docker.com/engine/install/ubuntu/)
- [Docker Compose 插件官方安装说明](https://docs.docker.com/compose/install/linux/)
- [Caddy 自动 HTTPS 的官方说明](https://caddyserver.com/docs/automatic-https)
