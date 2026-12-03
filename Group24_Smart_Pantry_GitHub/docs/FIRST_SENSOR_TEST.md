# 12 月 2 日：焊好排针后，测试第一根传感器

适用：QT Py ESP32-S3 8 MB / 无 PSRAM（5426）、Adafruit HX711（5974）、5 kg 四线传感器（4541）。使用现有 `firmware/hx711.py`，引脚与 `firmware/config.example.json` 的第 1 路一致。

目前：你手里有 1 块已焊排针的 QT Py，2 块已焊排针的 HX711、面包板、传感器、USB 数据线和一袋跳线；另外 2 块 HX711 在队友手里。Mac 已完成 MicroPython 烧录和 REPL 验证，尚未用万用表检查。补好 VIO 后在 L 档已有变化的原始读数，但还未完成机械固定、重复加载/卸载和克数校准；USB 网页实际串流也待用户确认。

**12/2 供电勘误：旧版漏接了 VIO。以下已改为 VIN、VIO 都接 QT Py 3V，共五根跳线；已按旧版接线的同学先看 [补第五根线](WIRING_CORRECTION.md)，无需重焊背面焊桥。用户已确认补线后 L 档原始读数改善，机械固定与校准仍待完成。**

本页保留新板首测顺序：检查焊接 → 单独连接 QT Py、装 MicroPython → 断电接第一路 → 读原始数值。当前已能进 REPL 的板子跳过重新烧录；之后可先用 [USB 实时面板](USB_LIVE.md) 看计数变化，再按 [验收顺序](VALIDATION.md) 完成机械固定、每路校准和库存联动。

**Mac 用户：接线照本页，电脑环境用 [Mac 安装指南](SETUP_MAC.md)，烧录和测试命令见 [Mac 首测](MAC_FIRST_TEST.md)。下面电脑命令为 Windows PowerShell 示例。**

## 1. 接电脑以前，检查刚焊的排针

照片能看见安装方向，不能证明焊点没有短路或虚焊。请今天帮忙焊接的人、TA 或会用万用表的队友做一次断电检查；可以直接给对方看这句话：

> 请检查 QT Py 两排针和两块 HX711 的逻辑排针有没有连锡、虚焊，断电测一下 QT Py 的 5V/GND、3V/GND，以及 HX711 的 VIN/GND、VIO/GND 有没有异常短路，并检查排针到焊盘的连接。

电容可能让万用表短暂响一下，不能只听到一声就判短路；持续接近零欧的电源对地连接需要排查。没有万用表时，先完成电脑工具安装和断电接线，等这项检查完成再通电。

小电池的型号、电压和接法不清楚，这次不接。QT Py 上的白色四孔插座是 STEMMA QT 接口，不是电池插座。桌上散落的螺丝、金属称重条不要碰到电路板焊点。[QT Py 接口说明](https://learn.adafruit.com/adafruit-qt-py-esp32-s3/pinouts)

每次插拔跳线、换模块、拧传感器线端子，都先拔 USB；不要带电改线。普通 USB Hub 不能当成已确认有电气隔离的保护装置。

## 2. 先准备电脑，再只接 QT Py

下面以 Windows PowerShell 为例。先解压项目，在能看见 `run.py`、`firmware`、`docs` 的那一层文件夹里打开终端。电脑端命令在 PowerShell 输入；后面标明“板子里的命令”的代码才在 `>>>` 输入。

先按 [Windows 安装指南](SETUP_WINDOWS.md) 安装 Python 并进入项目目录。没有 `.venv` 时创建一次；已有环境则跳过第一条：

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install esptool mpremote
```

若找不到 `.\.venv\Scripts\python.exe`，先核对当前目录和安装指南中的环境创建步骤；不要只输入 `pip`，避免装到另一个 Python 环境。本文直接使用该环境的解释器，无需先激活。

焊接检查完成后：

1. 暂时不接任何跳线和传感器，只给 QT Py 接 USB。两块 HX711 可以留在照片中的位置，但不能有任何接向 QT Py 的导线。
2. USB-C 小头插 QT Py，USB-A 大头插电脑数据口。电脑只有 USB-C 时，可通过普通 Hub 的 USB-A 数据口转接；这只解决接口问题。
3. 运行 `.\.venv\Scripts\python.exe -m mpremote connect list`，记下新出现的 `COM` 端口，也可在 Windows 设备管理器的“端口”里查看。以下 `COM5` 都是示例，须替换成实际端口。
4. 若板子明显异常发热、有异味或电脑反复提示 USB 过流，立即拔 USB，返回焊接检查。

## 3. 给新板安装 MicroPython

出厂可能已有测试程序或其他固件；焊排针本身不会装入我们的程序。本项目使用 **MicroPython**。若已经能确认 `sys.implementation` 显示 `micropython`，可跳过擦除和烧录。

1. 打开 [ESP32_GENERIC_S3 下载页](https://micropython.org/download/ESP32_GENERIC_S3/)。在普通 **Firmware → Releases** 下选稳定版本的 **`.bin`**，不要选 `.app-bin`、`.uf2` 或 Octal-SPIRAM 版本。
2. 在项目根目录新建 `data` 文件夹（已有就用已有的）；PowerShell 可运行 `New-Item -ItemType Directory -Force data`。旧版压缩包没有这个文件夹，需要自己创建。将下载文件放进去，重命名为 `micropython-s3.bin`，最终位置为 `项目文件夹/data/micropython-s3.bin`。不要出现 `.bin.bin` 双扩展名。`data/README.md` 只是目录说明；固件需要自行下载，无需发给队友或上传 GitHub。
3. 保持 USB 连接，按住板上 `BOOT/DFU` 按钮，轻按并松开 `RESET`，然后松开 `BOOT/DFU`。重新查实际 COM 端口。
4. 在电脑终端逐条运行，上一条成功再继续：

```powershell
.\.venv\Scripts\python.exe -m esptool --chip esp32s3 --port COM5 flash-id
.\.venv\Scripts\python.exe -m esptool --chip esp32s3 --port COM5 erase-flash
.\.venv\Scripts\python.exe -m esptool --chip esp32s3 --port COM5 write-flash 0x0 data/micropython-s3.bin
```

`flash-id` 应识别 ESP32-S3；你买的型号应为 8 MB Flash。若识别不符，先核对型号和端口。`erase-flash` 会清除板内现有程序和文件，已有个人文件的板子应先备份。若某条命令一直停在 Connecting，再按第 3 步进入下载模式并重新核对端口，不要反复盲试其他 COM 口。

烧录完成后按一下 RESET；COM 口可能改变，重新运行 `.\.venv\Scripts\python.exe -m mpremote connect list`。这里的地址是 **`0x0`**，不是课程中其他 ESP32 板可能使用的 `0x1000`。[MicroPython 安装说明](https://micropython.org/download/ESP32_GENERIC_S3/)、[esptool 命令](https://docs.espressif.com/projects/esptool/en/latest/esp32s3/esptool/basic-commands.html)

电脑端运行：

```powershell
.\.venv\Scripts\python.exe -m mpremote connect COM5 repl
```

按 Ctrl+C，然后在出现的 `>>>` 后逐行输入以下板子命令，不要把 `>>>` 本身复制进去：

```python
import sys, os
print(sys.implementation)
print(os.uname())
```

看到 `micropython` 和 ESP32-S3 相关信息，说明 USB、烧录和交互已跑通。按 **Ctrl+]** 退出串口，回到 PowerShell；此处不是 Ctrl+D。然后拔 USB，开始接线。暂时不上传 `main.py`。

## 4. 按照片方向找孔

把面包板摆成第 3 张照片的方向：**QT Py 在左边，USB 口朝左；两块 HX711 在右上方，绿色端子在上面。** 先用靠近 QT Py 的那一块 HX711，最右边那块暂时不接。

在这个方向上，面包板同一个数字的 **a、b、c、d、e** 五孔互相连通；同一个数字的 **f、g、h、i、j** 是另一组。中间沟槽两侧互不连通。数字不同的列也不自动连通。例如 `a20` 到 `e20` 相通，但 `e20` 与 `f20` 不通；这只是举例，不是让你把电源接到 20 号。[面包板内部连接](https://learn.adafruit.com/breadboards-for-beginners/breadboards)

接某个引脚的方法：找到板上印的名字 → 顺着那根排针找到插入面包板的数字列 → 在**同一数字、同一侧五孔组**内选一个空孔插跳线。板子会挡住部分孔，且照片有视角偏移，因此以实物排针落孔为准。不要把线压在焊点上，不要在同一个孔里硬塞两根针。

QT Py 已跨中央沟槽摆放；继续确认两侧排针确实插在沟槽两侧。首次只做五线直连，不用上下两条红蓝电源轨，电源轨的红线也不会自动产生电。

## 5. 拿五根跳线，连接 QT Py 与第一块 HX711

两块板都插在面包板上时用五根公公线，即两端都有露出金属针的线。HX711 放在板外时用五根公母线，母头套 HX711 排针，公头插 QT Py 对应的面包板孔。颜色只方便辨认；找不到同色可用其他色，自己贴标签。

| 顺序 | 建议线色 | 一头接 QT Py | 另一头接第一块 HX711 |
|---|---|---|---|
| 1 | 黑 | `GND` 所在的五孔组 | `GND` 所在的五孔组 |
| 2 | 红 | `3V` 所在的五孔组 | `VIN` 所在的五孔组 |
| 3 | 橙 | `3V` 同一五孔组的另一个空孔 | `VIO` 所在的五孔组 |
| 4 | 黄 | `A0` 所在的五孔组 | `DATA` 所在的五孔组 |
| 5 | 蓝 | `A1` 所在的五孔组 | `SCK` 所在的五孔组 |

照片方向下，QT Py 上侧靠 USB 的三个标记依次是 `5V`、`GND`、`3V`；下侧靠 USB 开始是 `A0`、`A1`。电源用 **3V**，5V 空着。HX711 靠中央沟槽的六根针，从照片左到右依次是：

```text
VIN   VIO   GND   SCK   DATA   RATE
接3V  接3V  接地  接A1  接A0   空着
```

**HX711 的 SCK 接 QT Py 的 A1。QT Py 上另一个写着 SCK 的引脚这次不用。** `VIO` 给芯片的数字电源 DVDD 供电，本方案必须接 QT Py 3V，不能当成可悬空的输出。背面焊桥不用重焊，第五根跳线直接供电，不依赖焊桥状态。将 HX711 侧面 Rate 小开关拨到印着 **L** 的一端，RATE 排针不接线。官方说明文字与电路图的差异见 [供电勘误与依据](WIRING_CORRECTION.md)。

代码中的数字 `18, 17` 是芯片 GPIO 编号：A0 = GPIO18，A1 = GPIO17。它们不是面包板的 18 号和 17 号孔。[Adafruit 引脚映射](https://github.com/adafruit/circuitpython/blob/main/ports/espressif/boards/adafruit_qtpy_esp32s3_nopsram/pins.c)

## 6. 拿一根传感器，夹好它的四根细线

拿 PID 4541 的一根传感器和适合绿色端子的小螺丝刀。依旧断电。每根线操作相同：松开对应端子螺丝一点点 → 将已经剥好皮的导体插入螺丝下方的进线孔 → 拧紧 → 轻拉确认夹住。不要把线塞进上面的螺丝刀口；不要让夹子只夹住绝缘皮，也不要留下裸铜丝搭到隔壁端子。

| 传感器线色 | 夹进 HX711 的端子 |
|---|---|
| 红 | `E+` |
| 黑 | `E−` |
| 绿 | `A+` |
| 白 | `A−` |

你照片中，从左到右的六个绿色接线口标记是：

```text
E−    A−    A+    B+    B−    E+
黑线  白线  绿线  空着  空着  红线
```

最终以板子丝印为准；这套颜色对应你购买的 Adafruit 4541，其他传感器不能只凭颜色套用。传感器线接螺丝端子，不需要再焊接。[官方接线表](https://learn.adafruit.com/adafruit-hx711-24-bit-adc/pinouts)

接完后断电复查五根跳线的两端、没有碰在一起的裸线。请熟悉万用表的人检查整体 3V/GND 无异常短路。不要因为已经检查过空板，就省略接线后的检查。

## 7. 只用现有 hx711.py 读数

接线检查完成后插回 USB，重新确认 COM 端口。在项目根目录的 PowerShell 里运行：

```powershell
.\.venv\Scripts\python.exe -m mpremote connect COM5 fs cp firmware/hx711.py :hx711.py
.\.venv\Scripts\python.exe -m mpremote connect COM5 repl
```

第一条把电脑里的驱动复制到板子根目录；第二条打开交互窗口。按 Ctrl+C，出现 `>>>` 后逐行输入以下板子命令：

```python
from hx711 import HX711
import time
sensor = HX711(18, 17)
print(sensor.read_raw())
```

若能读出一个整数，再输入以下一行，按 Enter，出现 `...` 后再按一次 Enter，让循环开始：

```python
for i in range(60): print(sensor.read_raw()); time.sleep_ms(500)
```

约每半秒打印一次，60 次后自动结束。提前停止按 Ctrl+C；退出整个交互窗口按 Ctrl+]。这些命令由板子执行，不能用电脑的 `py firmware/hx711.py` 代替。[mpremote 使用方法](https://docs.micropython.org/en/latest/reference/mpremote.html)

这一步不需要 `config.json`、`calibration.json`、Wi-Fi、网页、API key，也不会改库存或保存校准值。若之前已经上传过完整 `main.py`，先用 Ctrl+C 停止它；今天这块新板按上述步骤只传驱动即可。

## 8. 怎么判断结果

| 现象 | 能说明什么 / 接下来做什么 |
|---|---|
| 连续输出整数，有小幅变化 | 已有 ADC 数据，但还需验证传感器接线和受力响应；不能直接宣称称重成功 |
| 正数或负数，数值很大 | 这是原始 ADC 计数，不是克；空载也不一定是 0 |
| 固定传感器后，小载荷使读数明显改变，卸载后大致回到原值 | 具备正常称重信号的基本迹象；再做安装后的校准与重复性检查 |
| `HX711 timeout` | 断电查 3V→VIN、3V→VIO、GND、A0→DATA、A1→SCK、插孔是否同组、焊点是否真正导通 |
| 始终为 0、−1，或完全不响应 | 单次 0 或 −1 可以是有效计数；长期固定且对合理加载无响应时，再查供电、DATA/SCK、端子和驱动时序，不凭一个数判模块损坏 |
| 长期卡在 8388607 或 −8388608 | 接近 ADC 量程端点；断电核对 E+/E−/A+/A−、端子接触及机械受力，不继续强压 |
| `No module named hx711` | 驱动没在板子根目录；退出 REPL 后重新执行复制命令 |
| `No module named machine` | 可能在电脑 Python 里运行了驱动，或板内是其他固件；回到 MicroPython REPL 检查 |
| 无串口 / 串口被占用 | Windows 查实际 COM 口，Mac 查 `/dev/cu.usbmodem...`；检查数据线，关闭占串口的 USB 实时面板服务、Thonny/Arduino/其他终端 |

没有支架时，可以在 REPL 或 USB 网页观察原始计数；手扶端部时的变化只能作定性观察，不能用于克数校准或准确率结论。要做可靠受力测试，先把传感器一端通过安装孔固定在刚性底座上，另一端连接承重部分，留出微小弯曲空间。不能把整根平压在桌上、把两端都锁死在同一平板，或压迫中间贴应变片的区域。不要用手掰弯来追求明显变化。本组 PID 4541 的具体摆放与加载方向见 [机械安装](../mechanical/README.md#摆放与受力方向)，不要仅凭“5kg”字样朝向判断。总负载包含托盘和连接件。[传感器安装说明](https://www.adafruit.com/product/4541)

## 9. 第二块 HX711 和后续项目怎么接上

先验证一套。然后拔 USB，将同一套五根跳线和同一根已验证的传感器接到第二块 HX711 的同名引脚，仍用 `HX711(18, 17)` 测一次。这样能逐块检查，不用同时排查两套线路。

两块都通过后，要同时连接两路：每块的 VIN、VIO 都接共用的 3V，GND 共地，每块保留各自的 DATA/SCK。第一路仍 A0/A1，第二路改成 A2→DATA、A3→SCK，对应 `HX711(9, 8)`。可用电源轨分配 3V 和 GND，但需要先用跳线把主控接到电源轨，不能两根针硬塞一个孔。两块 DATA 不得互相连接。

正式主程序的默认示例有三路。只接一路或两路时，按 [固件速查](HARDWARE.md) 只生成实际启用通道的配置，不能直接把三路示例当完成配置上传。

完整上线顺序：固定第一路托盘和底座 → 网页配置真实商品和实际启用通道 → 同步配置并上传依赖模块与 `config.json` → 空盘去皮及已知质量校准 → 重复加载/卸载、多个重量和偏载检查 → 放好实际食品并核对网页初始件数 → 上传 `main.py` 验证取放数量 → 网络断线及恢复。扩成三路后每路重新验证，不能复制另一根传感器的校准参数。具体命令见 [固件速查](HARDWARE.md)，验收记录见 [VALIDATION.md](VALIDATION.md)。

给队友交接时记录：模块编号、两块 HX711 分别的结果、接线照片、MicroPython 版本、无载/小载荷/卸载的原始读数。未固定时如实标记“仅 ADC 通信测试，未校准”。
