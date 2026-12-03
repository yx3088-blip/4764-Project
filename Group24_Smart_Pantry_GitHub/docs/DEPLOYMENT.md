# 运行与部署

电脑首次配置见 [Mac](SETUP_MAC.md) / [Windows](SETUP_WINDOWS.md)。以下 `python` 指已创建环境中的 Python；Mac 未激活环境时通常用 `python3`，Windows 可使用 `.\.venv\Scripts\python.exe`。

此项目包含 Python 后端与 SQLite，GitHub 托管源代码不会自动启动网站；不能只把 `web/` 上传到 GitHub Pages 当作完整服务。组装前的本地真实 USB 面板见 [USB_LIVE](USB_LIVE.md)，该模式不需要局域网或云部署。

本机：`python run.py`；真实模式：`python run.py --mode hardware`。默认只监听 127.0.0.1。数据存储在 `data/<mode>.db`，模拟队列与其同目录。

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
