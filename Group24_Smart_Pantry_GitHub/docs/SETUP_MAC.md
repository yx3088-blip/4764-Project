# 在 Mac 上运行 Smart Pantry

需要 Python 3.10 或更新版本。只演示网页时，电脑和浏览器就够了；连接真实传感器时再安装 USB 工具。

## 1. 打开项目并创建环境

解压完整 ZIP，或从 GitHub 克隆仓库。打开 Terminal，输入 `cd` 和一个空格，把 Finder 中包含 `run.py` 的项目文件夹拖入终端，按回车。运行：

```sh
ls run.py
python3 --version
python3 -m venv .venv
source .venv/bin/activate
```

已在同一目录创建过 `.venv` 的用户只需执行最后一行。若找不到 `python3` 或版本过低，安装较新版本后重新打开终端。[Python 官方 macOS 下载](https://www.python.org/downloads/macos/) · [Python 虚拟环境说明](https://docs.python.org/3/library/venv.html)

## 2. 先打开网页

```sh
python3 run.py --mode demo
```

保持终端运行，用浏览器打开 [本机网页](http://127.0.0.1:8764)。在 **Overview → Try the rack** 选 Lane 1，点 **Take one**。库存减少一件；点 **Confirm consumed → Confirm** 后，当天摄入才增加。网页模拟无需接板、安装其他软件包或填写 API key。按 **Control+C** 停服务；下次启动会读回同一份演示记录。

## 3. 可选：在网页看 USB 传感器

从未烧录或无法确认板上系统时，可用 `python3 -m pip install -r requirements-hardware.txt` 一次安装 mpremote 和烧录工具 esptool，然后按 [Mac 首次烧录与单路测试](MAC_FIRST_TEST.md) 检查主控和接线。已经能进入 MicroPython 的 `>>>`、第一路 HX711 已接到 GPIO18（DATA）和 GPIO17（SCK）时，沿用当前固件。

1. 停止旧网页服务。若正在 mpremote 窗口看读数，先按 **Control+C** 停止采样，再按 **Control+X** 退出串口。保持 USB 插在 Mac 上。
2. 在项目目录、已激活的环境中运行：

```sh
python3 -m pip install mpremote
python3 -m mpremote connect list
```

3. 找到实际的 `/dev/cu.usbmodem…` 端口；下面以 `1301` 为例。如果板上还没有 `hx711.py`，先复制驱动：

```sh
python3 -m mpremote connect /dev/cu.usbmodem1301 fs cp firmware/hx711.py :hx711.py
```

4. 使用同一端口启动并刷新网页：

```sh
python3 run.py --mode demo --usb-port /dev/cu.usbmodem1301
```

**Overview → USB 实时传感器** 出现后，空载静置至 **采集中**，再操作承重端观察有符号的千计数和曲线。下方库存仍是模拟库存。归零、读图与退出步骤见 [USB 实时操作](USB_LIVE.md)。固定托盘后进行克数校准和真实库存接入，见 [接线与固件](HARDWARE.md)。

## 4. 运行测试

在项目目录运行 Python 测试。测试使用临时数据和本机 HTTP，电脑可以不连接传感器。

```sh
python3 -m unittest discover -s tests -v
```

另有网页状态测试；安装了 Node.js 18+ 时执行 `node --test tests/ui_state.test.cjs`。过去的软件测试和实物进度见 [验证记录](TEST_RESULTS.md)。

| 常见问题 | 处理 |
|---|---|
| 找不到 `run.py` | 进入实际解压或克隆目录中能看到 `run.py`、`web` 和 `firmware` 的那一层，再运行命令。 |
| 服务提示 `Address already in use` | 回到旧服务终端按 **Control+C**，或启动时另加 `--port 8765`，浏览器改开 `http://127.0.0.1:8765`。 |
| 找不到串口或提示占用 | 退出 mpremote、Thonny 等串口窗口，检查 USB 数据线，再运行 `python3 -m mpremote connect list`，用当前端口重启。 |
