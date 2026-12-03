# 现有材料与完整组装

第一次焊排针或使用面包板，请先读 [组装、焊接、接线：一步一步做](BUILD_STEP_BY_STEP.md)。本页保留材料清单和 USB/联网操作；引脚速查见 [HARDWARE.md](HARDWARE.md)。

电脑命令在含 `run.py` 的项目根目录执行，先按 [Mac](SETUP_MAC.md) 或 [Windows](SETUP_WINDOWS.md) 创建 `.venv`。Windows 示例使用 `.\.venv\Scripts\python.exe`，Mac 使用 `./.venv/bin/python`，无需激活环境；带 `COM5` 的示例须替换成实际设备端口。

12/2 更新：你手里的 QT Py 和 2 块 HX711 已焊排针，另 2 块 HX711 在队友手里；已有跳线，尚无万用表检查。Mac 已完成 MicroPython 烧录和 REPL 验证；用户已确认补接 VIO、RATE 为 L，并读到变化的原始计数。机械固定、安装后的校准和重复加载/卸载尚未完成，Mac + QT Py 的 USB 网页串流也尚未回报成功。下表保留原采购总数；旧接法更正见 [供电勘误](WIRING_CORRECTION.md)。

## 现有材料怎么用

| 材料 | 手头数量 | 本项目用途 |
|---|---:|---|
| 5 kg 四线 load cell，PID 4541 | 5 | 三路各用 1 个，留 2 个备用 |
| Adafruit HX711，PID 5974 | 4 | 三路各用 1 块，留 1 块备用 |
| QT Py ESP32-S3，PID 5426 | 1 | 唯一主控；不依赖组员 Lab kit 的 HUZZAH |
| 半尺寸面包板 | 1 | 先搭单路；三路摆不下时借第二块或使用公母线 |
| USB-A → USB-C 数据线 | 1 | 主控供电、烧录和串口；电脑须有匹配的数据端口 |
| M3/M4/M5/M6 螺丝、螺母、垫片套装 | 1 | 先核对实际孔径/螺纹/长度，不凭套装名称决定螺丝 |
| 原清单 Male/Male 跳线，PID 758 | 0 | 该商品未买；12/2 已拿到其他跳线，从中挑两端都是金属针的公公线 |
| 托盘、底座、连接/间隔块、电子盒、底座连接件 | 待打印 | 先完成并验证一条称重通道，再复制 |

原表总计 $97.93 包含未买的 $3.95 跳线；按表内价格扣除后，绿色材料小计 $93.98。不是已核对的实际账单，税运费另查。

## 你现在可以独立完成的工作

1. **电脑演示。** 在项目目录运行 `.\.venv\Scripts\python.exe run.py`（Mac 用 `./.venv/bin/python run.py`），打开 http://127.0.0.1:8764。练习取出、确认食用、放回、离线和补传。此步骤不需要任何电子元件。
2. **USB 原始数据与网页。** 当前已完成烧录的 QT Py 无需重刷；按 [USB 实时面板](USB_LIVE.md) 把原始计数送到本机网页。显示的变化量不是克，也不更新库存。新板才需要下文的 MicroPython/REPL 测试。
3. **Wi-Fi 和 API 可达性。** 安装正确固件后，先验证联网，再用现有 `transport.py` 读取服务端 health；这一步不产生库存事件。
4. **准备演示商品和标签。** 每路选一种、至少 20 g 的完整包装商品，准备同款数件，拍清营养标签，核对每份/每容器以及未知咖啡因。包装上的净含量不能代替整件称重数据，毛重等借到秤再填。
5. **准备打印需求。** 决定每路放几件、托盘的大致尺寸、侧壁和前挡板位置。传感器孔距和螺纹必须等实际测量后确定。

焊接已完成的模块先做电气检查，再做单路连接和 ADC 读数；打印件仍需实测，定量校准需在传感器固定后进行。现在不能把未固定的读数当成称重准确率。

## 让组员或实验室提供什么

| 优先级 | 需要的东西 | 用途 |
|---|---|---|
| 先拿 | 2.54 mm 跳线，建议约 20–30 根；按摆放方式准备公公/公母 | 电源、地和每路 DATA/SCK；可先从 Lab kit 清点 |
| 需要时安排 | 焊台、焊锡、夹具及会焊排针的人；检查剩余模块是否已焊排针 | 尚未焊好的 HX711 排针及已有焊点返修 |
| 接电前 | 万用表、小螺丝刀、剥线/剪线工具 | 通断、供电和螺丝端子连接 |
| 打印前 | 卡尺、合适的螺丝刀/内六角 | 测孔距、螺纹和安装空间 |
| 定量测试前 | 刚性底座、下垫块、上连接块和托盘，以及匹配孔位的紧固件 | 固定一端、使另一端承重；可先借板材与工具制作等效支架 |
| 校准前 | 已知质量砝码，或可用于称量参考物及完整商品的电子秤 | 将 ADC 数值换算成克，并测实际包装毛重 |

Lab kit 的具体内容尚未核实；不能假定其中包含焊台、卡尺或秤。工具可以借用或在实验室使用，不需要为了这一次项目全套购买。

连接方式：板子都已焊公排针且插在面包板上时，多用公公线；HX711 固定在面包板外且露出公排针时，通常需要公母线。每块模块需 VIN、VIO、GND、DATA、SCK 五根跳线；单路直连 5 根，单路经过电源轨共 7 根。三路共 6 根独立信号线，另加供电和地线，按每块模块 5 根及两根主控到电源轨的引线，共 17 根，不含跨电源轨和延长线。传感器自身的四根引线不计入跳线数量。

HX711 的传感器螺丝端子是预焊的，但这不等于逻辑排针已经焊好。不要把裸跳线临时塞进未焊的 PCB 孔作为可靠连接。[模块说明](https://www.adafruit.com/product/5974)

## 第一阶段：只有 USB 也能做

Lab 0 使用 HUZZAH、`ESP32_GENERIC` 和地址 `0x1000`。你的芯片是 **ESP32-S3**，选 [ESP32_GENERIC_S3 普通版 .bin](https://micropython.org/download/ESP32_GENERIC_S3/)，该版本支持无 PSRAM；本项目不选 `spiram-oct`。安装地址用 **0x0**。不要混用 Lab 0 的固件。

1. 将板子放在干燥、非金属表面，连接 USB 数据线。
2. Windows 在设备管理器或 `.\.venv\Scripts\python.exe -m mpremote connect list` 找到实际端口；Mac 用 `./.venv/bin/python -m mpremote connect list`。只有烧录连接需要时才按住 BOOT/DFU，轻按 RESET，再松开 BOOT，进入 ROM 下载模式。
3. 新板才需要在电脑安装工具并烧录。下面是 Windows 示例，COM5 和文件名都需替换成实际值；擦除 Flash 会清除板内原有程序和文件，如有需要先备份。当前已确认 MicroPython 的板子跳过擦除和烧录。Mac 使用 [Mac 操作步骤](MAC_FIRST_TEST.md) 的 `./.venv/bin/python -m ...` 与实际 `/dev/cu.usbmodem...` 端口。

```sh
.\.venv\Scripts\python.exe -m pip install esptool mpremote
.\.venv\Scripts\python.exe -m esptool --chip esp32s3 --port COM5 flash-id
.\.venv\Scripts\python.exe -m esptool --chip esp32s3 --port COM5 erase-flash
.\.venv\Scripts\python.exe -m esptool --chip esp32s3 --port COM5 write-flash 0x0 ESP32_GENERIC_S3-your-version.bin
.\.venv\Scripts\python.exe -m mpremote connect COM5 repl
```

新版 esptool 使用 `erase-flash` / `write-flash`；旧版本可能显示下划线名称，以安装版本的 `--help` 为准。烧录后按 RESET；USB 端口号如改变，重新查找。看到 CIRCUITPY 磁盘并不代表已经运行 MicroPython，本项目不能直接当成 CircuitPython 脚本使用。

在设备 REPL 运行：

```python
import sys, os, gc
print(sys.implementation)
print(os.uname())
print(gc.mem_free())
```

应能进入 `>>>`，看到 MicroPython 和 ESP32-S3 信息。此时先不复制 `main.py`，因为它会要求实际传感器、配置和校准文件。

USB/BOOT 依据：[QT Py 官方说明](https://learn.adafruit.com/adafruit-qt-py-esp32-s3/pinouts)；烧录命令依据：[Espressif esptool](https://docs.espressif.com/projects/esptool/en/latest/esp32s3/esptool/basic-commands.html)。

### 无传感器的网络测试

电脑端另开终端，使用 8765，避免与 8764 的 demo 服务冲突：

Windows PowerShell：

```powershell
$env:PANTRY_TOKEN = "replace-with-your-random-token-at-least-16-characters"
.\.venv\Scripts\python.exe run.py --mode hardware --host 0.0.0.0 --port 8765
```

macOS 终端：

```sh
export PANTRY_TOKEN="replace-with-your-random-token-at-least-16-characters"
./.venv/bin/python run.py --mode hardware --host 0.0.0.0 --port 8765
```

只在可信局域网做 HTTP 调试；电脑防火墙允许该服务的专用网络访问。电脑和 QT Py 应处于可相互访问的网络。当前 Wi-Fi 配置是普通 SSID/密码连接，首次建议用普通 2.4 GHz WPA/WPA2 网络或允许设备互访的个人热点；需要校园账号认证或网页登录的网络不能直接照搬这个流程。

复制现有客户端，然后在 REPL 中测试。下面为 Windows 端口示例；Mac 用 `./.venv/bin/python -m mpremote connect /dev/cu.usbmodem实际编号 ...`。同一串口不能同时被 USB 实时面板和 REPL 使用，先停止前者：

```sh
.\.venv\Scripts\python.exe -m mpremote connect COM5 fs cp firmware/transport.py :transport.py
.\.venv\Scripts\python.exe -m mpremote connect COM5 repl
```

```python
import network, time
wifi = network.WLAN(network.STA_IF)
wifi.active(True)
wifi.connect("YOUR_WIFI", "YOUR_PASSWORD")
for _ in range(40):
    if wifi.isconnected():
        break
    time.sleep(0.5)

print(wifi.isconnected())
print(wifi.ifconfig())
```

连接成功后：

```python
import asyncio
from transport import Client
client = Client("http://YOUR_PC_LAN_IP:8765", "YOUR_PANTRY_TOKEN", allow_http=True)
print(asyncio.run(client.request("/api/health")))
```

预期 `{'ok': True}`，说明板子到电脑 API 可达。端口、IP、网络隔离或防火墙有误时先解决网络，不需要接传感器排查。

## 第二阶段：焊接与单路电路

先只用 1 根 load cell、1 块 HX711、1 块 QT Py。让熟悉焊接的人先焊排针并检查焊点；焊接和更改接线时拔掉 USB。

### 传感器 → HX711

| 传感器引线（该 Adafruit 型号） | HX711 接线端子 |
|---|---|
| 红 | E+ |
| 黑 | E− |
| 绿 | A+ |
| 白 | A− |

接线看端子丝印，实际线色如不一致以对应传感器标识为准。B+、B− 不用。端子夹住裸导体而不是绝缘皮，轻拉检查固定；不要让相邻裸线相碰。

### HX711 → QT Py

| HX711 | 通道 1 | 通道 2 | 通道 3 |
|---|---|---|---|
| VIN | 3V 电源轨 | 同一 3V 电源轨 | 同一 3V 电源轨 |
| VIO | 同一 3V 电源轨 | 同一 3V 电源轨 | 同一 3V 电源轨 |
| GND | GND 电源轨 | 同一 GND 电源轨 | 同一 GND 电源轨 |
| DATA | A0 / GPIO18 | A2 / GPIO9 | SDA / GPIO7 |
| SCK | A1 / GPIO17 | A3 / GPIO8 | SCL / GPIO6 |

三路 RATE 开关先放 L（10 SPS），RATE 外接针和 B 通道不接。每块 VIO 都必须接 QT Py 提供的同一 3V 电源轨；背面焊桥不用重焊，跳线供电不依赖焊桥。这里 SCK 是 HX711 的信号名，并不是让所有模块都接 QT Py 标为 SCK 的同一个引脚；SDA/SCL 此处作为普通 GPIO 使用，也不是接入 STEMMA QT 插座。

QT Py 跨面包板中央沟槽插入；确认引脚没有被同一条内部导电排短接。断电用万用表检查 3V/GND 不短路、地线共通，通电分别检查每块 VIN、VIO 对 GND 的电压接近 3.3 V。USB 给 QT Py 供电，QT Py 3V 再供给 HX711 的 VIN 和 VIO；不把 HX711 逻辑接到 5 V。

依据：[HX711 官方原理图](https://github.com/adafruit/Adafruit-HX711-24-bit-ADC-PCB/blob/main/Adafruit%20HX711%20ADC%20Breakout.sch)、[PCB 布线](https://github.com/adafruit/Adafruit-HX711-24-bit-ADC-PCB/blob/main/Adafruit%20HX711%20ADC%20Breakout.brd)、[QT Py pinout](https://learn.adafruit.com/adafruit-qt-py-esp32-s3/pinouts)。官方文字与四线示例的供电矛盾见 [12/2 勘误](WIRING_CORRECTION.md)。

初查只复制 `hx711.py`，在 REPL 中读取原始数据：

```python
from hx711 import HX711
sensor = HX711(18, 17)
print(sensor.read_raw())
```

先确认不超时、不持续饱和。原始读数不是克数，未固定的传感器也不能用来评估称重准确率。

## 第三阶段：先完成一条机械通道

每路力的传递顺序是：

```text
食品 → 托盘 → 上连接块 → 传感器受力端
                              ↓ 经过传感器弹性梁
桌面 ← 固定底座 ← 下垫块 ← 传感器固定端
```

1. 本组 PID 4541 按安装螺孔面朝上、中间双圆贯穿孔在侧面摆放；出线端通过下垫块/底座固定。
2. 无出线的另一端固定上连接块，托盘只连接到这个受力端，载荷向下。用实物箭头及 [机械方向说明](../mechanical/README.md#摆放与受力方向) 核对，不能仅凭“5kg”字样辨认；当前用户照片未清楚显示方向箭头。
3. 中间应变区域悬空，不压住、不灌胶、不打孔；托盘和上连接块不能碰到底座、桌面、外壳或相邻托盘。
4. 固定端电线做应力释放并留松弛弯，不让线缆拉住托盘。螺丝不能顶穿或跨接本应活动的部分。
5. 三路底座连接件只连接固定框架，不能把三块活动托盘连成一个承重面。

这是官方要求的“一端固定、另一端受力”的应用结构。[传感器安装说明](https://www.adafruit.com/product/4541)

### 打印前的测量与顺序

当前工作区未找到 STL/STEP/3MF 等模型文件，因此白色行目前只能确认为待打印清单，不能确认模型已完成。若组员已有模型，应先拿实际传感器和螺丝逐项核对。

| 项目 | 打印前必须确认 |
|---|---|
| load cell | 标称外形约 75 × 12.7 × 12.7 mm；实测孔距、螺纹、固定端/受力端、出线位置 |
| 食品托盘 | 商品长宽高、容纳件数、侧壁、前挡板、手部取放空间 |
| 上下连接块 | 螺丝长度、垫片厚度、螺纹啮合长度、满载间隙 |
| 底座 | 防倾覆尺寸、传感器固定面刚性、相邻通道间隙 |
| 电子盒 | 实际面包板和模块排列、USB 插拔、RESET/BOOT 操作、端子接线与散热空间 |

先打印 **1 套底座 + 连接块/垫块 + 1 个托盘**，验证后再复制两套。电子盒、盖子、线夹和底座连接件最后做；不需要等全部外壳打印完成才开始单路联调。若能借到刚性板材、垫块和合适工具，也可先做等效临时支架验证受力结构。

5 kg 是单根传感器的额定总负载，包含托盘及其他加载到受力端的零件；去皮不会增加额定承重。初次测试用轻载，打印支架的实际强度也需要单独确认。

## 第四阶段：校准、端到端验证、再扩成三路

1. 在 hardware 网页只配置通道 1；填入借秤测得的完整单件毛重和当前件数。首次不要给未安装的通道 2/3 建配置，否则固件会等待不存在的传感器。
2. 电脑执行 `.\.venv\Scripts\python.exe tools/configure_device.py --url http://127.0.0.1:8765`（Mac 将解释器换成 `./.venv/bin/python`）。设置的 PANTRY_TOKEN 与服务一致；编辑生成的 `firmware/config.json` 中 Wi-Fi 和 `base_url=http://电脑IP:8765`。
3. 复制配置、`device_core.py`、`sampling.py`、`hx711.py`、`transport.py`、`calibrate.py` 到板子。
4. 机械装好后，空托盘去皮，用真实已知重量校准。例如真正的 500 g 砝码可运行 `calibrate.run(1, 500)`。没有准确参考物时，不要把标着 500 mL 的水瓶当成 500 g 标准。
5. 用 `calibrate.monitor(1)` 做重复加载/卸载，再检查多个已知重量与同一物体在托盘中心、各边缘的偏载读数，记录误差和卸载回零。`Saved lane` 只表示保存参数，不能代替这些检查。通过后移走砝码，放入登记数量的商品。若重量、数量或机械结构变了，先复查校准、更新基线和配置。
6. 最后复制 `main.py` 并重启。首启需要有效时钟，联网校时成功后运行。完整命令见 [接线与固件](HARDWARE.md)。
7. 拿走一件 → 串口 `Queued`、`Synced` → 网页库存减少 → 待确认 → 点击确认食用 → 营养增加。
8. 再验证一次拿走两件、放回两件，核对数量；放回关联原事件时营养不增加。联网数量测试完成后，再断网取放并恢复网络，核对两次物理动作分别有对应事件，补传不重复入账。
9. 单路通过后，排空队列并停止设备，复制另外两路结构、接入 HX711、逐路校准。网页登记通道 2/3，重新同步配置再启动。已有通道的自定义引脚会保留。
10. 在最终装配、固定线缆后复查各路零点与已知重量，再完成三路重复加载、偏载、相邻通道串扰、静置漂移和 [100 次实验记录](VALIDATION.md)。正式记录中不要混入软件模拟动作或未安装时的手压数据。

## 建议的三人分工

| 负责人 | 当前可交付工作 |
|---|---|
| 你 | 电脑 demo、QT Py USB/网络验证、商品与标签整理、拿到工具后的单路固件/网页联调 |
| 持有 Lab kit 的组员 | 清点可借跳线/排针/面包板，安排焊接和万用表支持 |
| 负责机械的组员 | 实测传感器与螺丝、CAD、先打印一套、检查间隙后复制三路 |

这只是建议分工。第一阶段的明确目标是：**一块 QT Py 能联网读到电脑 API；随后用一条正确安装、完成校准的通道驱动网页库存变化。**
