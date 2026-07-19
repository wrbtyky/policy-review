# v0.4.1 Hermes AI 返回结构兼容修复

本次小升级只修复“生成 AI 解读草稿后提示：Hermes 返回内容未通过报告结构校验”。

修复内容：

- 使用 Hermes Agent 官方对外模型名 `hermes-agent` 发起请求，底层实际模型仍由 Hermes 配置保持为 `gpt-5.6-sol`、`reasoning=medium`。
- 把报告 JSON 契约直接写入模型指令，不再只依赖可能被 Hermes 忽略的 `response_format`。
- 兼容 Markdown 代码围栏、JSON 前后说明、驼峰证据字段和常见中文重要程度。
- 仍然严格拒绝没有字段或页码证据的结论，AI 不会成为保单事实来源。
- 结构失败时只在服务器日志记录字段类型，不记录原始客户数据或模型全文。

本次升级没有数据库迁移，不会改变 `.env.production`、Hermes 密钥、AI 授权 Key、客户报告或登录密码。

## 一、Windows 上传升级包

在 Windows PowerShell 执行：

```powershell
scp "D:\保单检视\release\policy-review-v0.4.1-source.zip" YOUR_SSH_USER@YOUR_SERVER_IP:/tmp/
scp "D:\保单检视\release\policy-review-v0.4.1-SHA256.txt" YOUR_SSH_USER@YOUR_SERVER_IP:/tmp/
```

服务器密码按提示自行输入。

## 二、服务器校验并覆盖代码

登录服务器后执行：

```bash
cd /tmp
sha256sum -c policy-review-v0.4.1-SHA256.txt
```

必须看到：

```text
policy-review-v0.4.1-source.zip: OK
```

然后执行：

```bash
cd /opt/policy-review

cp apps/api/app/model_gateway.py \
  apps/api/app/model_gateway.py.backup-$(date +%Y%m%d-%H%M%S)

sudo unzip -o /tmp/policy-review-v0.4.1-source.zip -d /opt/policy-review
sudo chown -R "$(id -u):$(id -g)" /opt/policy-review

sudo docker compose --env-file .env.production up -d --build api
```

## 三、验证

```bash
curl -fsS https://review.example.com/api/health
echo
```

应看到：

```json
{"status":"ok","version":"0.4.1","ai":{"enabled":true,"entitlements":["analysis"]}}
```

然后回到网页，刷新并重新点击“生成 AI 解读草稿”。原来的授权 Key 不需要重新签发。

如果仍有提示，执行：

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production logs --tail=120 api
```

日志只需提供 `Hermes response structure validation failed` 附近几行；不要提供 `.env.production`、授权 Key、Hermes 密钥、PDF 密码或客户原始资料。
