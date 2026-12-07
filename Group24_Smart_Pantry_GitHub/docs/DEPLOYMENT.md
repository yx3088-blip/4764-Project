# 运行与部署

电脑首次配置见 [Mac](SETUP_MAC.md) / [Windows](SETUP_WINDOWS.md)。以下 `python` 指已创建环境中的 Python；Mac 未激活环境时通常用 `python3`，Windows 可使用 `.\.venv\Scripts\python.exe`。

此项目包含 Python 后端与 SQLite，GitHub 托管源代码不会自动启动网站；不能只把 `web/` 上传到 GitHub Pages 当作完整服务。组装前的本地真实 USB 面板见 [USB_LIVE](USB_LIVE.md)，该模式不需要局域网或云部署。

本机：`python run.py`；真实模式：`python run.py --mode hardware`。默认只监听 127.0.0.1。数据存储在 `data/<mode>.db`，模拟队列与其同目录。

## ntfy 手机提醒

1. 在 iPhone 安装 ntfy，允许通知，订阅一个只在测试人员之间分享的随机 topic。可以运行 `python -c "import secrets; print('pantry-' + secrets.token_hex(12))"` 生成名称。电脑与手机填写同一个 topic 和服务器。公共 `ntfy.sh` topic 适合模拟演示，实物使用可订阅受访问控制的 topic。 [ntfy 手机订阅](https://docs.ntfy.sh/subscribe/phone/)
2. 在包含 `run.py` 的目录，用 Windows CMD 设置 topic 并启动 demo。把示例值替换为刚订阅的名称。已有旧 demo 时，先在旧窗口按 Ctrl+C 停止。

   ```cmd
   set "NTFY_TOPIC=换成你订阅的topic"
   python run.py --mode demo
   ```

   PowerShell 使用 `$env:NTFY_TOPIC = '你的topic'`。Mac 可用 `export NTFY_TOPIC='你的topic'`。默认服务器是 `https://ntfy.sh`。使用课程服务器时，在同一窗口设置 `NTFY_SERVER` 为服务器 URL。如需鉴权，再设置 `NTFY_TOKEN` 为发布令牌。令牌仅放在后端。 [ntfy 发布和鉴权](https://docs.ntfy.sh/publish/)
3. 在网页打开 **Settings → Phone alerts (ntfy) → Send test alert**，把 iPhone 锁屏，检查系统通知。网页显示 ntfy 接收结果。再到 **Today → Try the Rack → − Take 1**，核对网页库存和标题为 **Smart Pantry demo** 的通知。网页无需对互联网开放。
4. 实物验收时，按 [接线与固件](HARDWARE.md) 固定并校准第一路，在网页设置商品及基线，让开发板在 `--mode hardware` 下提交真实库存事件。取下一件，核对网页待确认记录和手机提醒对应同一次取出。当前 USB 双传感器也可在网页启用真实库存联动并触发提醒，见 [USB 实物流程](USB_INVENTORY.md)；未启用联动时只显示重量。

每次有效取出发送通道和件数，达到低库存阈值时会在同一条消息中说明。无法匹配件数的重量变化会提示检查托盘。消息只包含通道和件数等库存摘要。待发送记录与库存事件一起保存，ntfy 暂时不可达时会重试。重复的设备事件不会再次入队。

### 确认食用后的摘要

启用 ntfy 后，每次 **Confirm consumed → Confirm** 会发送该日已确认的咖啡因、热量和糖合计。未标出的营养值会单独指出。可在 **Settings** 分别设定三项每日上限。某项当天第一次超过上限时，手机摘要的标题会标出超限，网页也会显示当前状态。当天之后的摘要继续显示超出量。在纽约时间的咖啡因截止时间及之后确认摄入已知含咖啡因的商品，也会单独触发提醒。

模拟演示可设咖啡因为 `200 mg`，截止时间为 `15:00`。在下午三点前确认第一瓶 **Cold brew**，合计 `120 mg`，收到普通摘要。确认第二瓶后合计 `240 mg`，比演示上限高 `40 mg`。如果第一瓶在下午三点或之后确认，会收到时间提醒。

概览中的 **Intake by product** 按日期和商品显示已确认的热量、糖、咖啡因、件数与每日已知合计占比。缺失的标签数据单独标明。

服务器设置 `GEMINI_API_KEY` 后，Gemini 用已计算的事实组织一句解释。例如第二瓶冷萃增加 `120 mg`，使当天咖啡因从 `120 mg` 升至 `240 mg`，比设定上限多 `40 mg`。程序填入商品名、数值和单位。Gemini 暂时不可用时，仍会发送基于这些事实的句子。用于实际饮食记录时，订阅受访问控制的 ntfy topic。

## 局域网与远程访问

局域网演示需要 `PANTRY_TOKEN`（至少 16 字符），使用 `--host 0.0.0.0`。使用可信 Wi-Fi，HTTP token 不加密。不要直接将 8764 端口公开到互联网。

如需远程 HTTPS：在你控制的主机上运行单个服务进程，放在 Caddy/Nginx 后面，使用真实域名与可信证书。反向代理应保留原 Host、Content-Length，禁止任意 CORS，限制请求体约 1.5 MB，标签请求超时至少 40 秒。服务仅绑定 loopback；数据库目录使用持久卷并备份。

Caddy 配置示例（替换域名）：

```caddy
pantry.example.edu {
    reverse_proxy 127.0.0.1:8764
}
```

服务器设置 `PANTRY_TOKEN` 与可选 `GEMINI_API_KEY` 后，启动 `python run.py --mode hardware`。手机通过 HTTPS URL 访问。固件设置相同域名、token、正确 CA 的 DER 文件，关闭 allow_http；先验证 `/api/device-config`，再测试事件上传。固件会拒绝证书错误及不支持的 chunked 响应，队列继续保留；确认代理输出 Content-Length。

本仓库不包含已部署的云服务、域名、凭据或证书。标准库 HTTP 服务适用于课程小规模演示；不含多租户、公开注册、账号权限或生产运维功能。
