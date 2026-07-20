# v0.6.4 页面与缴费核对升级

这份说明用于已经运行 v0.6.3 的服务器。正式 Release 发布前不要在服务器执行升级命令。

## 这次升级会改变什么

- 上传页改为紧凑的蓝红工作台，大标题不会再出现孤立换行。
- 月度缴费同时显示“原报告概览、逐月合计、差额、缺失月份和来源页码”。
- 有差异时必须修正或选择正式口径并填写说明，之后才能确认、导出或同步 Hermes。
- 页面显示版本发布日期；账号设置显示本服务器实际完成上线的时间。
- 发布前回滚备份只保留最近一次。日常自动备份仍按七天策略保留，不会被误删。

## 升级前

1. 打开 GitHub 的 v0.6.4 Release，下载源码 ZIP、SHA256 文件和 `release-manifest.json`。
2. 按 SHA256 文件核对源码 ZIP，结果必须显示 `OK`。
3. 在服务器确认当前健康：

```bash
curl -fsS https://你的保单检视域名/api/health
```

4. 创建本次升级前手工备份。目录名称必须以 `before-v0.6.4-` 开头。升级成功后，部署程序只保留最新一份 `before-v*` 目录。

## 安装源码和固定镜像

把源码 ZIP 上传到服务器 `/tmp`，解压到现有安装目录后检查：

```bash
cd /opt/policy-review
grep -n 'version = "0.6.4"' pyproject.toml
sudo docker compose --env-file .env.production config --quiet
```

随后从 `release-manifest.json` 复制完整的 API 和 Web 镜像摘要，使用受限部署程序执行：

```bash
sudo /usr/local/sbin/policy-review-deploy \
  v0.6.4 \
  'release-manifest.json 里的 apiImage' \
  'release-manifest.json 里的 webImage'
```

不要使用 `latest`，也不要只复制 SHA256 后半段。

## 升级后检查

```bash
curl -fsS https://你的保单检视域名/api/health
curl -fsS https://你的保单检视域名/api/meta
curl -fsS https://你的保单检视域名/api/health/ready
cd /opt/policy-review
sudo docker compose --env-file .env.production ps
```

应看到版本 `0.6.4`、`releasedAt`、`deployedAt`，就绪检查返回成功，长期容器均为运行或健康状态。

最后用一个测试 PDF 检查：标题不异常换行；缴费核对卡片能显示两套金额；有差异时未选择口径不能确认；PDF、长图和加密 HTML 页脚均显示 v0.6.4。

## 备份清理规则

- 新版本未通过健康检查：保留所有回滚材料，不执行清理。
- 新版本健康检查成功：发布前 restic 快照只保留最新一份；`/var/backups/policy-review-manual` 中只保留最新的 `before-v*` 目录或备份文件。
- 每日计划备份：继续保留七天，与发布前回滚快照分开处理。
- 不会删除 PostgreSQL 当前数据、Hermes 客户目录或 Nowledge Mem 内容。
