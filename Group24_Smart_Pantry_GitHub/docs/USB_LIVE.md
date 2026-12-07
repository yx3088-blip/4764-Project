# 用 USB 在网页上看 HX711 的实时变化（Mac / Windows）

> 2026-12-07 更新：当前同一托盘 A/B 双传感器 USB 联动使用 [USB_INVENTORY](USB_INVENTORY.md)。下文包含早期单路或独立 Wi-Fi 固件流程；校准、库存与通知功能以新指南和最新 [验证记录](TEST_RESULTS.md) 为准。

第一路 HX711 已接到 QT Py 的 A0（DATA，GPIO18）和 A1（SCK，GPIO17），并且在板上能用 `HX711(18, 17)` 读出数字时，就可以把这路信号显示在网页上。电脑通过 USB 启动临时采样脚本，在板子的 RAM 中运行，无需刷机、Wi-Fi 或克数校准。[mpremote 官方说明](https://docs.micropython.org/en/latest/reference/mpremote.html)

## 1. 从完整项目启动

新下载的完整 ZIP 或 GitHub 仓库已包含 USB 面板。先按对应平台说明创建环境、安装 mpremote，并确认板上有 `hx711.py`。[Mac 安装](SETUP_MAC.md) · [Windows 安装](SETUP_WINDOWS.md)

保持板子插在 USB 上。若正使用 mpremote，按 **Ctrl+C** 停止采样，再按 **Ctrl+X** 退出串口。若已运行普通网页服务，在它的终端按 **Ctrl+C** 停止。从含 `run.py` 的目录运行对应命令，端口换成你实际看到的名称。

**Mac Terminal**

```sh
source .venv/bin/activate
python3 run.py --mode demo --usb-port /dev/cu.usbmodem1301
```

**Windows PowerShell**

```powershell
.\.venv\Scripts\python.exe run.py --mode demo --usb-port COM5
```

服务运行期间保持终端打开。

### 已有旧 Mac 项目，使用单独的增量更新包

仅当原项目尚未包含 USB 功能、手中另有 `Group24_USB_Live_Update.zip` 时，才使用本步骤。把增量包放进“下载”文件夹，关闭旧服务和 REPL，然后在 Terminal 更新原项目并启动：

```sh
cd ~/Downloads/Group24_Smart_Pantry_GitHub
unzip -o ~/Downloads/Group24_USB_Live_Update.zip
source .venv/bin/activate
python3 run.py --mode demo --usb-port /dev/cu.usbmodem1301
```

安装增量更新后，下次直接按上方 Mac 启动命令运行。

## 2. 在网页上观察

1. 打开 [本机 Smart Pantry](http://localhost:8764)，选 **Overview**。顶部应出现 **USB 实时传感器**。保持空载、静置，采满前 10 个有效读数后会建立初始零点，状态变为 **采集中**。
2. 如需重新归零，卸载并静置约 2 秒，再点 **设为零点**。网页以最近 10 个有效读数的均值为零点。大数字为 **（原始计数 − 零点计数）÷ 1,000**，单位是千计数。未校准时无法从这个数字得出克数。
3. 轻压承重端片刻再松开，观察数字和最近 60 秒曲线。压下时可能往正向或负向变化。传感器还没固定时只观察响应，避免用手掰弯传感器。若串口断开或数据过期，当前读数会显示为 **—**，旧曲线变淡。

USB 面板显示真实采样。下方三路库存仍使用 demo 数据，可用 **Try the rack** 中的按钮模拟取放。按压传感器不会新增库存事件或营养记录。

称重条的临时按压方向：将两端安装螺孔所在的面朝上，出线端的实心金属稳住在桌边，另一端向桌外伸出。中间及另一端下方留空，轻压远离导线的那端螺孔附近，松开后看读数是否回落。不要按中间白胶、挖空处或拉扯导线，也不要把整条平贴桌面后向下压。手持只能检查变化；正式称重需要用安装孔固定一端、另一端承重，再用已知重量校准。参见 [Adafruit 安装说明](https://www.adafruit.com/product/4541)。

## 3. 停止或排查

按 **Ctrl+C** 停止电脑上的网页服务。若要回到板子命令行，Mac 运行 `python3 -m mpremote connect /dev/cu.usbmodem1301 repl`；Windows 运行 `.\.venv\Scripts\python.exe -m mpremote connect COM5 repl`。替换成实际端口。按 **Ctrl+C** 回到 `>>>` 后，重新执行 `from hx711 import HX711` 和 `sensor = HX711(18, 17)`。

| 现象 | 处理 |
|---|---|
| 找不到端口，或提示端口被占用 | 停止服务，退出其他 REPL 或串口工具。用项目环境中的 Python 运行 `-m mpremote connect list`，换成当前的 Mac 设备路径或 Windows COM 编号，再重启。 |
| 电脑提示 `No module named mpremote` | 用启动网页的同一解释器安装：Mac 已激活环境后运行 `python3 -m pip install mpremote`，Windows 运行 `.\.venv\Scripts\python.exe -m pip install mpremote`。 |
| 板子提示找不到 `hx711` | 停止服务，按对应平台安装指南的“复制驱动”步骤把 `firmware/hx711.py` 传到板上，再启动服务。 |
