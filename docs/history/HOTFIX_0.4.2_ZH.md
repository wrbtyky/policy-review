# v0.4.2 AI 解读报告排版修复

本次升级修复第 10 模块“AI 深度解读”中文字出框，并移除面向客户没有阅读价值的内部字段路径。

## 改动内容

- 网页、PDF、长图和加密 HTML 不再展示 `field_refs`、`page_refs`、`deterministicInsights...`、`policies[...]` 等内部证据路径。
- 证据路径仍保存在后台审核记录中，继续用于校验 AI 结论，只是不进入客户报告。
- 长图中的 AI 解读改为单列卡片，根据标题、正文和待确认内容自动增高。
- 英文的 `INFO / ATTENTION / IMPORTANT` 改为“提示 / 需关注 / 重要”。
- 客户报告不再显示模型接口名和 `reasoning` 参数，只保留“已经人工确认”的说明。
- 增加授权 Key 规范编码校验；已经签发的正常 Key 继续有效。

本次没有数据库迁移，不需要修改 `.env.production`，也不需要重新签发 AI 授权 Key。

## 一、Windows 上传

```powershell
scp "D:\保单检视\release\policy-review-v0.4.2-source.zip" YOUR_SSH_USER@YOUR_SERVER_IP:/tmp/
scp "D:\保单检视\release\policy-review-v0.4.2-SHA256.txt" YOUR_SSH_USER@YOUR_SERVER_IP:/tmp/
```

## 二、服务器校验并升级

```bash
cd /tmp
sha256sum -c policy-review-v0.4.2-SHA256.txt
```

必须看到：

```text
policy-review-v0.4.2-source.zip: OK
```

然后执行：

```bash
cd /opt/policy-review

sudo unzip -o /tmp/policy-review-v0.4.2-source.zip -d /opt/policy-review
sudo chown -R "$(id -u):$(id -g)" /opt/policy-review

sudo docker compose --env-file .env.production up -d --build api web
```

## 三、验证

```bash
curl -fsS https://review.example.com/api/health
echo
```

应看到 `"version":"0.4.2"`，并且 `ai.enabled` 仍为 `true`。

然后刷新网页，重新导出长图、PDF或加密 HTML。已有 AI 草稿和已确认解读不用重新生成。
