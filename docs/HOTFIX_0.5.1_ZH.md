# v0.5.1 Nowledge Mem 超时改为后台同步

本次小升级解决：客户文件已经成功写入，但审计记录长期显示：

```text
"memoryError": "TimeoutError"
"memoryStatus": "needs_attention"
```

原因是 Nowledge Mem 的写入时间超过同步 HTTP 请求等待时间。v0.5.1 改为：

- `保单检视.md` 先立即保存；
- 网页接口立即返回，不再等待记忆服务；
- Nowledge Mem 在后台继续写入；
- HTTP 超时后等待 15 秒，再检查记忆是否已经建立；
- 刷新报告或查询状态会安全重试，同一快照不会重复建立记忆。

## 1. Windows 上传

```powershell
scp "D:\保单检视\release\policy-review-v0.5.1-source.zip" ubuntu@43.162.107.129:/tmp/
scp "D:\保单检视\release\policy-review-v0.5.1-SHA256.txt" ubuntu@43.162.107.129:/tmp/
```

## 2. 服务器校验并覆盖

```bash
cd /tmp
sha256sum -c policy-review-v0.5.1-SHA256.txt
```

必须看到：

```text
policy-review-v0.5.1-source.zip: OK
```

然后执行：

```bash
cd /opt/policy-review

sudo unzip -o /tmp/policy-review-v0.5.1-source.zip -d /opt/policy-review
sudo chown -R "$(id -u):$(id -g)" /opt/policy-review
```

## 3. 增加后台验证等待时间

```bash
nano /opt/policy-review/.env.production
```

确认存在以下两行：

```text
NOWLEDGE_MEM_TIMEOUT_SECONDS=12
NOWLEDGE_MEM_VERIFY_DELAY_SECONDS=15
```

保存后重建桥接服务和 API：

```bash
cd /opt/policy-review

sudo docker compose --env-file .env.production up -d --build \
  hermes-crm-bridge api
```

## 4. 触发示例客户现有记录重试

```bash
REVIEW_FILE=$(ls -t \
  /home/ubuntu/hermes-workspaces/customers/示例客户/.policy-review-sync/reviews/review_*.json \
  | head -n 1)

REVIEW_ID=$(basename "$REVIEW_FILE" .json)

CRM_TOKEN=$(grep '^HERMES_CRM_SERVICE_TOKEN=' /opt/policy-review/.env.production \
  | tail -n 1 | cut -d= -f2-)

curl -sS --max-time 10 \
  -H "Authorization: Bearer $CRM_TOKEN" \
  "http://172.17.0.1:8788/api/insurance-review/v1/reviews/$REVIEW_ID"

unset CRM_TOKEN
echo
```

接口可能先显示 `pending` 或 `needs_attention`，因为真正的写入已经转到后台，这是正常现象。

等待 35 秒：

```bash
sleep 35

grep -hE '"memory(Status|Error|SyncedAt)"' "$REVIEW_FILE"
```

成功结果应包含：

```text
"memoryStatus": "synced"
"memorySyncedAt": "……"
```

原来的 `memoryError` 会被移除。

