# v0.5.0 Hermes 客户资料与 Nowledge Mem：傻瓜式升级说明

本次升级把“已人工确认的保单检视结果”写入 Hermes 的真实客户资料目录，不再依赖不存在的通用 CRM 数据库。

同步成功后，以客户“示例客户”为例，会得到：

```text
/home/ubuntu/hermes-workspaces/customers/示例客户/
├── 基本信息.md                 原文件保留，只增加一段“同时读取保单检视”的链接
├── 保单检视.md                 完整、已审核的保单资料
├── 保单检视.safe.md            不含姓名、保单号和完整金额的安全摘要
└── .policy-review-sync/         幂等与撤回审计记录，不要手工修改
```

完整 `保单检视.md` 还会写入 Nowledge Mem，便于 Hermes 检索产品名称、保障内容、生效日、到期日、缴费和价值信息。AI 解读不会写入客户资料。

## 开始前先知道四件事

1. 系统只搜索已经存在的客户文件夹，不会自动新建客户。
2. 即使姓名完全相同，也必须由你在网页中人工选择并确认目标客户。
3. 客户文件夹是事实主档；Nowledge Mem 只是检索副本。Nowledge Mem 暂时失败不会破坏客户文件，查询同步状态时会自动重试。
4. 普通检视资料仍按七天规则删除；只有你主动点击“确认并写入客户资料”的内容会进入 Hermes 并持续保存，直至撤回或删除。

## 第 1 步：Windows 上传升级包

在 Windows PowerShell 中执行：

```powershell
scp "D:\保单检视\release\policy-review-v0.5.0-source.zip" ubuntu@43.162.107.129:/tmp/
scp "D:\保单检视\release\policy-review-v0.5.0-SHA256.txt" ubuntu@43.162.107.129:/tmp/
```

出现密码提示时，输入服务器 `ubuntu` 账号密码。输入时屏幕不显示字符是正常现象。

## 第 2 步：服务器校验升级包

登录服务器后执行：

```bash
cd /tmp
sha256sum -c policy-review-v0.5.0-SHA256.txt
```

必须看到：

```text
policy-review-v0.5.0-source.zip: OK
```

没有出现 `OK` 时不要继续。

## 第 3 步：备份

本次没有数据库迁移，但升级前仍建议做一次数据库备份：

```bash
mkdir -p /home/ubuntu/policy-review-backups
cd /opt/policy-review

sudo docker compose --env-file .env.production exec -T postgres \
  pg_dump -U policy_review -d policy_review \
  > /home/ubuntu/policy-review-backups/before-v050-$(date +%Y%m%d-%H%M%S).sql
```

如果准备先用“示例客户”测试，再单独备份这个客户目录：

```bash
tar -czf /home/ubuntu/policy-review-backups/示例客户-before-v050-$(date +%Y%m%d-%H%M%S).tar.gz \
  -C /home/ubuntu/hermes-workspaces/customers 示例客户
```

这些备份含有客户资料，请妥善保管并在确认升级稳定后按你的保留规则删除。

## 第 4 步：覆盖新版程序

```bash
cd /opt/policy-review

sudo unzip -o /tmp/policy-review-v0.5.0-source.zip -d /opt/policy-review
sudo chown -R "$(id -u):$(id -g)" /opt/policy-review
```

这一步不会修改 `/home/ubuntu/hermes-workspaces/customers`。

## 第 5 步：确认 Nowledge Mem 正常

```bash
nmem status
```

如果状态正常，继续下一步。如果命令报错，先不要开启客户资料同步；基础保单解析和导出仍可正常使用。

## 第 6 步：生成一个专用连接令牌

执行：

```bash
openssl rand -hex 32
```

终端会显示一行 64 位随机字符。复制它，下一步要粘贴两次。

注意：这是“保单系统到客户资料桥接服务”的专用令牌，不是登录密码，也不能复用 Hermes 的 `API_SERVER_KEY`。

## 第 7 步：修改生产配置

```bash
cd /opt/policy-review
nano .env.production
```

找到原来的 `APP_INTEGRATION_ENABLED` 和 `HERMES_BASE_URL`，修改为：

```text
APP_INTEGRATION_ENABLED=true
HERMES_BASE_URL=http://host.docker.internal:8788
```

然后在文件末尾增加以下内容：

```text
HERMES_CRM_SERVICE_TOKEN=把第6步生成的64位字符粘贴到这里
HERMES_CUSTOMERS_HOST_DIR=/home/ubuntu/hermes-workspaces/customers
HERMES_BRIDGE_UID=1000
HERMES_BRIDGE_GID=1000
HERMES_BRIDGE_BIND_HOST=172.17.0.1
NOWLEDGE_MEM_BASE_URL=http://127.0.0.1:14242
NOWLEDGE_MEM_TIMEOUT_SECONDS=8
```

如果文件里已经存在这些项目，只修改原来的值，不要重复增加。

保存方法：按 `Ctrl+O`，按回车，再按 `Ctrl+X`。

## 第 8 步：确认目录和账号编号

逐行执行：

```bash
id -u ubuntu
id -g ubuntu
test -d /home/ubuntu/hermes-workspaces/customers && echo "客户目录正常"
ip -4 address show docker0 | grep 172.17.0.1
```

正常情况下前两条都显示 `1000`，第三条显示“客户目录正常”，最后一条能看到 `172.17.0.1`。

如果 UID 或 GID 不是 `1000`，回到 `.env.production`，把 `HERMES_BRIDGE_UID` 和 `HERMES_BRIDGE_GID` 改成实际显示的数字。

## 第 9 步：启动新版

```bash
cd /opt/policy-review

sudo docker compose --env-file .env.production up -d --build \
  hermes-crm-bridge api web
```

等待约一分钟，然后查看状态：

```bash
sudo docker compose --env-file .env.production ps
```

`hermes-crm-bridge`、`api` 和 `web` 应显示为运行中；桥接服务最终应显示 `healthy`。

## 第 10 步：检查三条连接

先检查私有桥接服务：

```bash
curl -fsS http://172.17.0.1:8788/health
echo
```

应看到类似：

```json
{"status":"ok","configured":true,"nowledge_mem":"enabled"}
```

再检查 API 容器能否访问桥接服务：

```bash
sudo docker compose --env-file .env.production exec -T api python -c \
  "import urllib.request; print(urllib.request.urlopen('http://host.docker.internal:8788/health', timeout=5).read().decode())"
```

最后检查网站版本：

```bash
curl -fsS https://review.selfeve.com/api/health
echo
```

应看到：

- `"version":"0.5.0"`
- `"integration":{"enabled":true}`

## 第 11 步：在网页中实际同步“示例客户”

1. 打开 `https://review.selfeve.com`，重新阅读并勾选新版隐私声明。
2. 打开已经确认的示例客户保单检视报告。
3. 滚动到最下方“HERMES 客户资料”。
4. 点击搜索候选客户。
5. 选择目录名称为“示例客户”的候选人。若出现多个相似姓名，必须人工核对后再选。
6. 点击“确认并写入客户资料”。
7. 页面显示“已写入客户资料”后，再执行下一步检查。

## 第 12 步：确认文件和 Nowledge Mem 状态

服务器执行：

```bash
find /home/ubuntu/hermes-workspaces/customers/示例客户 \
  -maxdepth 3 -type f -printf '%P\n' | sort
```

应能看到：

```text
基本信息.md
保单检视.md
保单检视.safe.md
.policy-review-sync/reviews/review_……json
```

检查记忆同步状态：

```bash
grep -h '"memoryStatus"' \
  /home/ubuntu/hermes-workspaces/customers/示例客户/.policy-review-sync/reviews/*.json
```

正常结果包含：

```text
"memoryStatus": "synced"
```

如果显示 `needs_attention`，刷新网页中的同步状态，桥接服务会使用同一个快照 ID 重试，不会产生重复保单记录。

## 第 13 步：让 Hermes 读取资料

在默认 Hermes 中询问：

```text
请读取示例客户的客户资料和保单检视资料，列出已有保单的产品名称、保障类型、生效日期和到期日期，并注明信息来自保单检视。
```

Hermes 可以通过 `基本信息.md` 中的链接读取 `保单检视.md`，也可以从 Nowledge Mem 检索到同一份已审核内容。

## 如何撤回写入

在网页同一客户的 Hermes 区域点击撤回。撤回后：

- 当前 `保单检视.md` 会改成“没有处于已同步状态的记录”；
- Nowledge Mem 会同步更新，不再保留当前有效保单正文；
- 审计 JSON 仍保留撤回状态，避免以后重复写入无法追踪。

不要直接删除 `.policy-review-sync`。如果必须人工恢复，先停止 `hermes-crm-bridge`，再使用第 3 步的客户目录备份。

## 常见问题

### 网页仍显示“客户连接器尚未启用”

检查 `.env.production` 中是否同时存在：

```text
APP_INTEGRATION_ENABLED=true
HERMES_BASE_URL=http://host.docker.internal:8788
HERMES_CRM_SERVICE_TOKEN=一串64位字符
```

然后重新构建 API：

```bash
sudo docker compose --env-file .env.production up -d --build api
```

### 候选客户为空

系统不会自动建客户。先确认客户目录确实存在：

```bash
test -d /home/ubuntu/hermes-workspaces/customers/示例客户 && echo "存在"
```

### 报错“客户文件写入被安全策略拒绝”

这通常表示客户目录里已经有一个人工创建的 `保单检视.md`。系统会拒绝覆盖人工文件。请先备份并改名原文件，再重新同步。

### Nowledge Mem 暂时失败

先执行：

```bash
nmem status
sudo docker compose --env-file .env.production logs --tail=100 hermes-crm-bridge
```

日志和审计记录只保存错误类型，不写入客户保单正文。恢复后刷新同步状态即可重试。
