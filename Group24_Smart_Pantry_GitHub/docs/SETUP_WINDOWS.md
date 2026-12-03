# 在 Windows 上运行 Smart Pantry

以下使用 PowerShell 和 Python 3.10 或更新版本。网页和 USB 工具共用项目中的 `.venv`。命令直接调用环境内的 Python，可用于限制运行 PowerShell 激活脚本的电脑。

## 1. 打开项目并创建环境

完整 ZIP 先右键 **全部提取**；从 GitHub 克隆的项目直接使用仓库文件夹。在资源管理器进入包含 `run.py` 的目录，在地址栏输入 `powershell` 并回车。执行：

```powershell
Get-Item .\run.py
py -3 --version
py -3 -m venv .venv
```

若命令名 `py` 不可用，试 `python --version`。若版本为 3.10+，可运行 `python -m venv .venv`；否则先安装 Python 并重开 PowerShell。已有同一项目的可用 `.venv` 时可跳过创建步骤。[Python 官方 Windows 下载](https://www.python.org/downloads/windows/) · [Python 虚拟环境说明](https://docs.python.org/3/library/venv.html)

## 2. 先打开网页

```powershell
.\.venv\Scripts\python.exe run.py --mode demo
```

保持 PowerShell 运行，用浏览器打开 [本机网页](http://127.0.0.1:8764)。在 **Overview → Try the rack** 选 Lane 1，点 **Take one**。库存减少一件；点 **Confirm consumed → Confirm** 后，当天摄入才增加。网页模拟无需接板、额外软件包或 API key。按 **Ctrl+C** 停服务，重启会恢复原演示记录。

## 3. 可选：在网页看 USB 传感器

新板或不确定是否已有 MicroPython 时，可用 `.\.venv\Scripts\python.exe -m pip install -r requirements-hardware.txt` 一次安装 mpremote 和烧录工具 esptool，然后按 [Windows 首次烧录与单路测试](FIRST_SENSOR_TEST.md) 检查，跳过已完成的环境创建步骤。已经能进入 MicroPython 的 `>>>`、第一路 HX711 已接到 GPIO18（DATA）和 GPIO17（SCK）时，沿用当前固件。

1. 停止旧网页服务。若正在 mpremote REPL 看读数，按 **Ctrl+C** 停止采样，再按 **Ctrl+X** 退出串口。保持 USB 连接。
2. 在项目目录安装 USB 工具并查端口：

```powershell
.\.venv\Scripts\python.exe -m pip install mpremote
.\.venv\Scripts\python.exe -m mpremote connect list
```

3. 找到本机的 `COM` 端口；下面用 `COM5` 举例。若板上还没有 `hx711.py`，先复制驱动：

```powershell
.\.venv\Scripts\python.exe -m mpremote connect COM5 fs cp firmware/hx711.py :hx711.py
```

4. 替换为同一端口启动服务，刷新网页：

```powershell
.\.venv\Scripts\python.exe run.py --mode demo --usb-port COM5
```

在 **Overview → USB 实时传感器** 空载静置至 **采集中**，再操作承重端查看千计数和曲线。下方库存仍由 demo 模拟。归零、读图与退出步骤见 [USB 实时操作](USB_LIVE.md)。固定完成后的克数校准和真实库存接入见 [接线与固件](HARDWARE.md)。

## 4. 运行测试

在项目目录运行 Python 测试。测试使用临时数据和本机 HTTP，电脑可以不连接传感器。

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

安装了 Node.js 18+ 时，还可运行 `node --test tests/ui_state.test.cjs` 检查网页状态。记录见 [验证结果](TEST_RESULTS.md)。

| 常见问题 | 处理 |
|---|---|
| 找不到 `run.py` 或 `.venv\Scripts\python.exe` | 确认已解压 ZIP，在项目根目录打开 PowerShell，运行第 1 步创建环境。 |
| 提示端口已占用（例如 `WinError 10048`） | 在旧服务窗口按 **Ctrl+C**，或启动时添加 `--port 8765`，打开 `http://127.0.0.1:8765`。 |
| COM 端口不存在或访问被拒绝 | 关闭仍连接板子的 mpremote、Thonny 或串口监视器；在设备管理器的“端口”中核对当前编号，再用 `mpremote connect list` 的结果重试。 |
