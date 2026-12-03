# Mac：第一次烧录和单路测试

接线、传感器、MicroPython 固件和板内代码与 Windows 相同；电脑端改用 Terminal（终端）、`python3` 和 `/dev/cu.usbmodem…` 端口。Intel Mac 和 Apple 芯片 Mac 都按以下流程操作。[MicroPython 串口与烧录说明](https://micropython.org/download/ESP32_GENERIC_S3/)

**12/2 接线勘误：旧版漏接 HX711 的 VIO。VIN、VIO 都须接 QT Py 3V；已经接好四根线时按 [补第五根线](WIRING_CORRECTION.md) 操作。本组已确认补线后有变化的原始计数，机械固定与克数校准仍待完成。已能进入 MicroPython REPL 的这块板无需重新烧录，可直接按 [Mac 运行指南](SETUP_MAC.md) 或 [USB 实时面板](USB_LIVE.md) 继续。**

焊后还未检查的板子，先按 [首次测试第 1 步](FIRST_SENSOR_TEST.md#1-接电脑以前检查刚焊的排针) 做断电检查。换 Mac 不改变这一步，也不改变小电池暂时不接的安排。

## 1. 打开终端，进入项目文件夹

解压项目。按 Command+空格，搜索 Terminal 并打开。在终端输入 `cd` 和一个空格，把能直接看到 `run.py`、`firmware`、`docs` 的文件夹从 Finder 拖进终端，再按回车。

输入 `ls`，确认输出里能看到 `run.py` 和 `firmware`；后面的命令都在这一层执行。

## 2. 安装电脑工具

```sh
python3 --version
```

需要 Python 3.10 或更新版本。没有可用版本时，从 [Python 官方 macOS 下载页](https://www.python.org/downloads/macos/) 安装，重新打开终端并进入项目文件夹。

逐条运行：

```sh
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install esptool mpremote
```

`.venv` 是此项目专用的 Python 工具环境，可避免向系统 Python 安装软件时报权限或 externally-managed-environment 错误。以后每次新开终端，进入项目文件夹并运行 `source .venv/bin/activate` 即可，不需要重复创建和安装。不要用 `sudo pip` 或强行改系统 Python。[esptool 官方安装方法](https://docs.espressif.com/projects/esptool/en/latest/esp32s3/installation.html)

## 3. 只接主控，查端口

焊接检查完成后，先只给 QT Py 接 USB，不接 HX711 跳线。Mac 只有 USB-C 时，可用支持数据传输的 C-to-C 线，或用 USB-C Hub 的 USB-A 数据口接现有 A-to-C 线。Hub 的 PD 充电输入口不用于连接主控传数据。

```sh
python3 -m mpremote connect list
```

找到类似 `/dev/cu.usbmodem1101` 的设备。下面这个名字只是示例，全部替换成你实际看到的端口；不要选蓝牙串口。如果不能确定是哪一个，拔掉板子列一次，再插上列一次，比较新出现的设备。[mpremote 端口查询](https://docs.micropython.org/en/latest/reference/mpremote.html)

## 4. 安装 MicroPython

先在项目根目录的终端运行下面一行，确保有 `data` 文件夹；已经存在时不会清空其中内容。旧版压缩包没有这个文件夹，需要自己创建。

```sh
mkdir -p data
```

也可在 Finder 中，在 `run.py` 所在的同一层新建文件夹，名称填 `data`。

按 [首次测试第 3 步](FIRST_SENSOR_TEST.md#3-给新板安装-micropython) 下载 **ESP32_GENERIC_S3 普通版的稳定发布 `.bin`**，放进刚才的 `data` 文件夹，重命名为 `micropython-s3.bin`。不是 `.app-bin`、`.uf2` 或 Octal-SPIRAM 版本。最终位置是 `项目文件夹/data/micropython-s3.bin`；压缩包中的 `data/README.md` 只是目录说明，不能拿它烧录。

保持 USB 连接，按住 BOOT/DFU，轻按并松开 RESET，再松开 BOOT/DFU。重新查端口。然后逐条执行：

```sh
python3 -m esptool --chip esp32s3 --port /dev/cu.usbmodem1101 flash-id
python3 -m esptool --chip esp32s3 --port /dev/cu.usbmodem1101 erase-flash
python3 -m esptool --chip esp32s3 --port /dev/cu.usbmodem1101 write-flash 0x0 data/micropython-s3.bin
```

先确认识别的是 ESP32-S3，购买的型号应有 8 MB Flash。擦除会清空板内原程序和文件；已经装好 MicroPython 的板子不需要因为换电脑就重新擦除。若一直停在 Connecting，重新进入下载模式并查端口。[固件和地址](https://micropython.org/download/ESP32_GENERIC_S3/)

烧录完成按 RESET，再查端口，名称可能改变。进入板子的交互窗口：

```sh
python3 -m mpremote connect /dev/cu.usbmodem1101 repl
```

按 **Control+C**，看到 `>>>` 后逐行输入：

```python
import sys, os
print(sys.implementation)
print(os.uname())
```

看到 `micropython` 和 ESP32-S3 信息后，按 **Control+]** 退出交互窗口。这里用 Control，不是 Command。拔 USB。

## 5. 断电接第一路，然后测试

按 [首次测试第 4–6 步](FIRST_SENSOR_TEST.md#4-按照片方向找孔) 接好第一块 HX711 和一根传感器。五根跳线为 QT Py **3V→VIN、3V→VIO、GND→GND、A0→DATA、A1→SCK**；两根电源线都取自同一个 3V 引脚的同组空孔，背面焊桥不用重焊。接线检查通过后插回 USB，再查端口。

电脑终端执行：

```sh
python3 -m mpremote connect /dev/cu.usbmodem1101 fs cp firmware/hx711.py :hx711.py
python3 -m mpremote connect /dev/cu.usbmodem1101 repl
```

按 Control+C，出现 `>>>` 后输入板子代码：

```python
from hx711 import HX711
import time
sensor = HX711(18, 17)
print(sensor.read_raw())
```

能读出整数后输入：

```python
for i in range(60): print(sensor.read_raw()); time.sleep_ms(500)
```

按回车，出现 `...` 后再按一次回车。约每半秒读一次，共 60 次。停止用 Control+C；退出串口用 Control+]。原始值不是克数，正常响应和报错处理见 [首次测试第 8 步](FIRST_SENSOR_TEST.md#8-怎么判断结果)。此阶段仅上传驱动，不需要完整主程序、网页或 Wi-Fi。

## 6. 在 Mac 上运行网页

单路 HX711 已能通过串口读出数字时，可通过 USB 在网页上观察实际按压的变化量。见 [USB 实时读数和曲线](USB_LIVE.md)。

另开一个终端、进入同一项目文件夹，运行 `python3 run.py`，浏览器打开 http://127.0.0.1:8764。Mac 不使用 Windows 的 `start.cmd`。

后续真实模式需要设置 token 时，Mac 的终端写法是：

```sh
export PANTRY_TOKEN='replace-with-your-random-token-at-least-16-characters'
python3 run.py --mode hardware --host 0.0.0.0 --port 8765
```

先按真实模式流程配置商品、通道、校准和设备网络，再连接完整固件。Mac 上的网页与 Windows 使用同一套应用代码。
