# v0.3.0 五个分析模块：傻瓜式升级说明

这次升级不会改变您现有的登录账号、客户资料和七天自动删除规则，也不需要开启 AI。升级后，网页、PDF、长图和加密 HTML 都会增加以下内容：

- 家庭保障状况梳理
- 家庭保障亮点
- 家庭保险资产配置推荐
- 低利率时代是长期历史趋势
- 保障优化建议

其中“家庭保险资产配置推荐”是保障功能账户的整理，不会自动推荐具体保险产品或金额；“低利率时代”模块不使用实时利率，不预测未来收益。

## 开始前先确认

以下命令分为两处执行：

- 标有“Windows PowerShell”的命令，在您自己的 Windows 电脑运行。
- 标有“服务器”的命令，在登录 `YOUR_SSH_USER@YOUR_SERVER_IP` 后运行。

每个代码框一次复制一整段即可。任何一步出现红色报错，请先停下，不要继续执行下一步。

## 第一步：在服务器备份数据库

登录服务器：

```powershell
ssh YOUR_SSH_USER@YOUR_SERVER_IP
```

系统提示密码时，输入服务器密码。输入过程中屏幕不会显示星号，这是正常现象，输入完按回车。

登录成功后，在服务器运行：

```bash
cd /opt/policy-review
mkdir -p ~/policy-review-backups
BACKUP=~/policy-review-backups/policy-review-before-0.3.0-$(date +%Y%m%d-%H%M%S).dump
sudo docker compose --env-file .env.production exec -T postgres pg_dump -U policy_review -Fc policy_review > "$BACKUP"
ls -lh "$BACKUP"
```

最后一行应显示一个 `.dump` 文件，并且文件大小不能是 `0`。

## 第二步：从 Windows 上传升级包

先不要关闭刚才的服务器窗口。再打开一个新的 Windows PowerShell 窗口，运行：

```powershell
scp "D:\保单检视\release\policy-review-v0.3.0-source.zip" YOUR_SSH_USER@YOUR_SERVER_IP:/tmp/
scp "D:\保单检视\release\SHA256SUMS.txt" YOUR_SSH_USER@YOUR_SERVER_IP:/tmp/
```

系统再次询问密码时，输入服务器密码。

## 第三步：在服务器校验升级包

回到已经登录服务器的窗口，运行：

```bash
cd /tmp
sha256sum -c SHA256SUMS.txt
```

必须看到：

```text
policy-review-v0.3.0-source.zip: OK
```

如果不是 `OK`，不要解压，重新上传两个文件后再试。

## 第四步：升级并重启

在服务器一次执行下面整段：

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production stop api worker web caddy
sudo unzip -o /tmp/policy-review-v0.3.0-source.zip -d /opt/policy-review
sudo chown -R "$(id -u):$(id -g)" /opt/policy-review
sudo docker compose --env-file .env.production build
sudo docker compose --env-file .env.production run --rm migrate
sudo docker compose --env-file .env.production up -d
```

构建可能需要几分钟。看到命令提示符重新出现后，再继续下一步。

## 第五步：检查是否成功

在服务器运行：

```bash
curl -fsS https://review.example.com/api/health
```

结果中应包含：

```json
"version":"0.3.0"
"retention":{"days":7}
```

再运行：

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production ps
```

`api`、`worker`、`web`、`postgres`、`redis` 和 `caddy` 应处于运行状态。

## 第六步：刷新浏览器缓存

- Windows 浏览器打开 `https://review.example.com`，按 `Ctrl+F5`。
- iPhone 或 iPad 请关闭原网页标签，再重新打开网站。
- 如果把网站添加到了主屏幕，请完全关闭该 PWA 后再打开。

重新导入一份报告后，在网页报告和导出文件里应看到五个新增模块。

## 如果升级后页面打不开

在服务器运行：

```bash
cd /opt/policy-review
sudo docker compose --env-file .env.production ps
sudo docker compose --env-file .env.production logs --tail=150 api web caddy
```

把完整输出复制给 Codex 即可。不要把 `.env.production`、数据库密码或 PDF 密码发出来。

## 重要边界

- 原 PDF、解密副本和 PDF 密码仍按处理流程及时清除。
- 结构化客户资料仍在创建满 7 天后由 Worker 自动删除。
- 所有结论只基于上传资料，未见或无法确认的信息会显示为“待确认”。
- 本系统非保险公司官方系统，展示内容仅供检视、沟通和研究参考。
- 具体产品匹配仍未开放；未来接入正式产品库并经过人工确认后再实施。
