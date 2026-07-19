# v0.4.0 AI 授权与 Hermes 对接：傻瓜式升级说明

本次升级增加两组可选能力：

1. 获得 AI 授权 Key 后，通过 Hermes 中的 `gpt-5.6-sol` 生成深度解读草稿；草稿可以人工修改、保存和确认，确认后进入网页、PDF、长图和加密 HTML。
2. 用解析出的客户姓名在 Hermes CRM 中搜索候选人；出现同名时显示手机号后四位、出生日期和证件后四位，必须人工选择后才能追加检视结果。

基础 PDF 解析、确定性分析和报告导出仍不需要 AI，也不需要授权 Key。

## 一、先升级程序

### 1. 在服务器备份数据库

```bash
cd /opt/policy-review
mkdir -p ~/policy-review-backups
BACKUP=~/policy-review-backups/policy-review-before-0.4.0-$(date +%Y%m%d-%H%M%S).dump
sudo docker compose --env-file .env.production exec -T postgres pg_dump -U policy_review -Fc policy_review > "$BACKUP"
ls -lh "$BACKUP"
```

### 2. 在 Windows PowerShell 上传文件

```powershell
scp "D:\保单检视\release\policy-review-v0.4.0-source.zip" YOUR_SSH_USER@YOUR_SERVER_IP:/tmp/
scp "D:\保单检视\release\SHA256SUMS.txt" YOUR_SSH_USER@YOUR_SERVER_IP:/tmp/
```

### 3. 回到服务器校验并升级

```bash
cd /tmp
sha256sum -c SHA256SUMS.txt
```

必须看到：

```text
policy-review-v0.4.0-source.zip: OK
```

然后执行：

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production stop api worker web caddy
sudo unzip -o /tmp/policy-review-v0.4.0-source.zip -d /opt/policy-review
sudo chown -R "$(id -u):$(id -g)" /opt/policy-review
sudo docker compose --env-file .env.production build
sudo docker compose --env-file .env.production run --rm migrate
sudo docker compose --env-file .env.production up -d
```

检查版本：

```bash
curl -fsS https://review.example.com/api/health
```

应看到 `"version":"0.4.0"`。此时 AI 和 Hermes CRM 默认仍然关闭，原有功能可以正常使用。

## 二、准备 Hermes 的两个内部地址

需要从 Hermes 确认以下信息：

- 模型网关完整地址：必须是 Hermes 已配置 `gpt-5.6-sol` 的 OpenAI 兼容接口，例如 `http://host.docker.internal:端口/v1/chat/completions`。
- Hermes 服务令牌：只保存在服务器，不显示在网页中。
- CRM 服务根地址：必须实现 `/api/insurance-review/v1` 下的候选客户、客户详情、追加审核、查询状态和撤回接口。

如果当前 Hermes 只有网页或命令行、没有上述 API，请先不要开启开关。把 Hermes 的接口文档或相关配置文件提供给 Codex，再按真实接口补齐适配，不能猜地址，更不能直接修改 CRM 数据库。

## 三、开启 AI 解读

先生成一条仅服务器知道的授权签名密钥：

```bash
openssl rand -hex 32
```

复制输出结果，然后编辑配置：

```bash
cd /opt/policy-review
nano .env.production
```

找到或新增以下内容，把尖括号内容替换为真实值：

```text
APP_AI_FEATURE_ENABLED=true
APP_AI_ENTITLEMENTS=analysis
APP_AI_LICENSE_SECRET=<刚才生成的64位字符>
OPENAI_MODEL=gpt-5.6-sol
OPENAI_REASONING_EFFORT=medium
HERMES_MODEL_GATEWAY_URL=<Hermes模型网关完整地址>
HERMES_MODEL_TIMEOUT_SECONDS=120
HERMES_SERVICE_TOKEN=<Hermes服务令牌>
```

在 nano 中按 `Ctrl+O`、回车保存，再按 `Ctrl+X` 退出。然后重启：

```bash
sudo docker compose --env-file .env.production up -d --build
curl -fsS https://review.example.com/api/health
```

健康检查中的 `ai.enabled` 应变成 `true`。

## 四、签发一个 AI 授权 Key

下面示例给登录账号 `admin` 签发 30 天 AI 解读权限：

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production exec api python -m app.ai_license issue --days 30 --username admin
```

命令会输出一整行以 `PR-AI1.` 开头的 Key。只把这一行交给被授权的使用者，不要把 `APP_AI_LICENSE_SECRET` 或 `HERMES_SERVICE_TOKEN` 交出去。

如果实际登录账号不是 `admin`，把命令最后的 `admin` 改成实际用户名。

## 五、在网页绑定并使用 AI

1. 登录 `https://review.example.com`。
2. 打开一份已经完成人工确认的检视报告。
3. 在页面底部找到“AI 深度解读”。
4. 粘贴获得的授权 Key，并再次输入当前登录密码。
5. 点击“验证并绑定当前账号”。
6. 点击“生成 AI 解读草稿”。
7. 逐项修改综合摘要、标题、重要程度、解读内容和待确认说明。
8. 先点击“保存草稿”，确认无误后点击“人工确认并加入报告”。
9. 再导出 PDF、长图或加密 HTML，正式报告中才会出现 AI 解读。

未经人工确认的草稿不会进入任何正式报告。

## 六、开启 Hermes CRM 客户匹配

确认 Hermes 已实现 CRM 契约后，再编辑：

```bash
cd /opt/policy-review
nano .env.production
```

设置：

```text
APP_INTEGRATION_ENABLED=true
HERMES_BASE_URL=<Hermes CRM 内部服务根地址>
HERMES_SERVICE_TOKEN=<Hermes服务令牌>
```

保存并重启：

```bash
sudo docker compose --env-file .env.production up -d
```

网页使用顺序：

1. 打开已经解析的客户报告。
2. 在页面底部点击“按姓名查找 Hermes 客户”。
3. 如果出现多个同名客户，核对手机号后四位、出生日期和证件后四位。
4. 点击正确候选人旁边的“确认是此客户”。
5. 系统只建立关联，此时还没有写入客户资料。
6. 报告人工确认完成后，再点击“确认并追加检视结果”。

同一审核快照重复点击不会生成重复记录。没有可靠候选人时不要随便选择，应先在 Hermes CRM 中建档或补齐资料后重新匹配。

## 七、出现问题时复制这些日志

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production ps
sudo docker compose --env-file .env.production logs --tail=200 api
```

可以把日志复制给 Codex，但不要发送 `.env.production`、AI 授权 Key、Hermes 服务令牌、数据库密码或 PDF 密码。
