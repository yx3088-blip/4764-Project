# 接线与固件

> 2026-12-07 更新：当前同一托盘 A/B 双传感器 USB 联动使用 [USB_INVENTORY](USB_INVENTORY.md)。下文包含早期单路或独立 Wi-Fi 固件流程；校准、库存与通知功能以新指南和最新 [验证记录](TEST_RESULTS.md) 为准。

本页是速查表。第一次动手请读 [组装、焊接、接线：一步一步做](BUILD_STEP_BY_STEP.md)；材料和 USB 测试见 [材料与组装安排](ASSEMBLY.md)。电脑环境先按 [Mac](SETUP_MAC.md) 或 [Windows](SETUP_WINDOWS.md) 创建项目内 `.venv`；USB 原始计数网页见 [USB 实时面板](USB_LIVE.md)。实际重量与库存联动需先完成机械固定和每路校准；配置文件可按下文先准备。

硬件：QT Py ESP32-S3（PID 5426，8 MB flash、无 PSRAM），三组 5 kg load cell + Adafruit HX711（PID 5974）。两只额外 load cell 和一块 HX711 可留作备用。

## 默认接线

| 通道 | QT Py DATA 标签 / GPIO | QT Py SCK 标签 / GPIO |
|---|---|---|
| 1 | A0 / 18 | A1 / 17 |
| 2 | A2 / 9 | A3 / 8 |
| 3 | SDA / 7 | SCL / 6 |

每块 HX711 的 **VIN → QT Py 3V、VIO → QT Py 3V、GND → GND**，DATA/SCK 按上表，共五根直连跳线。HX711 使用专用数据/时钟接口，并非 I²C；SDA/SCL 此处只是普通 GPIO。VIO 是数字电源输入，本方案必须供给 3.3 V，不能悬空；背面焊桥不用重焊。RATE 开关先用 L（10 SPS）。**12/2 已纠正旧版漏接 VIO 的指引，补线方法、官方电路依据与待测状态见 [供电勘误](WIRING_CORRECTION.md)。**

load cell → HX711 的 A+/A−、E+/E−；Adafruit 对应线色为绿/白、红/黑。实物若不同，应以其标识为准。B 通道不使用。三路机械受力应独立，托盘不可擦碰外壳，传感器安装完成后再校准。只用 3.3 V 逻辑，避免将 5 V 接入 ESP32 GPIO。

依据：[QT Py ESP32-S3 pinout](https://learn.adafruit.com/adafruit-qt-py-esp32-s3/pinouts)、[HX711 官方原理图](https://github.com/adafruit/Adafruit-HX711-24-bit-ADC-PCB/blob/main/Adafruit%20HX711%20ADC%20Breakout.sch)、[PCB 布线](https://github.com/adafruit/Adafruit-HX711-24-bit-ADC-PCB/blob/main/Adafruit%20HX711%20ADC%20Breakout.brd)。官方 pinout 页的 VIO 文字与电路图有矛盾，见上述勘误。

## 准备设备

1. 新板安装适用于 ESP32-S3、无 PSRAM 的 MicroPython 固件，使用 [官方固件页](https://micropython.org/download/ESP32_GENERIC_S3/) 的烧录说明（普通版 .bin，地址 0x0）。本组当前 QT Py 已完成此项，不需重复擦除。Lab 0 的 HUZZAH / ESP32_GENERIC / 0x1000 不适用于这块板。确认版本支持 `asyncio.open_connection(..., ssl=SSLContext)`。不要选择要求 Octal PSRAM 的版本。
2. 按 README 启动 8765 端口的 hardware 服务，在网页配置已安装通道的商品与当前件数。将 `firmware/config.example.json` 复制为 `firmware/config.json`，填写 2.4 GHz Wi-Fi 和电脑的局域网 URL（包括端口 8765）。
3. Windows 运行 `.\.venv\Scripts\python.exe tools/configure_device.py --url http://127.0.0.1:8765`；Mac 运行 `./.venv/bin/python tools/configure_device.py --url http://127.0.0.1:8765`。工具从服务器复制实际 lane revision、baseline 和 unit weight；只保留网页中已配置的通道。`PANTRY_TOKEN` 应与服务一致。不要把 localhost 作为设备访问电脑的地址。若自选其他服务端口，所有 URL 都应相应修改。
4. 用 Thonny 或 mpremote 复制 `device_core.py`、`sampling.py`、`hx711.py`、`transport.py`、`calibrate.py`、`config.json` 到设备根目录。第一次校准前先不要复制 `main.py`。

如使用 mpremote，Windows PowerShell：

```powershell
.\.venv\Scripts\python.exe -m pip install mpremote
.\.venv\Scripts\python.exe -m mpremote connect COM5 fs cp firmware/device_core.py firmware/sampling.py firmware/hx711.py firmware/transport.py firmware/calibrate.py firmware/config.json :
.\.venv\Scripts\python.exe -m mpremote connect COM5 repl
```

Mac 将上述解释器 `.\.venv\Scripts\python.exe` 换成 `./.venv/bin/python`，其余 `-m mpremote ...` 不变；将 `COM5` 换成 `./.venv/bin/python -m mpremote connect list` 查询到的实际 `/dev/cu.usbmodem...` 端口。两种系统都无需先激活虚拟环境，重新插 USB 后再次查询端口。上传或校准前先停止占用串口的 USB 实时面板服务、REPL 或其他监视器。

## 校准

在设备 REPL 中：

```python
import calibrate
calibrate.run(1, 500)
calibrate.monitor(1)
```

先按 [机械安装](../mechanical/README.md) 固定底座、传感器和托盘。按提示先保持空托盘（托盘及连接件保留），再放 **实际已知 500 g** 的砝码；没有 500 g 时传入参考物经称量的真实质量。Ctrl+C 停止 monitor。每个已安装通道分别执行，未安装的通道不运行、不加入配置。比例为负时不强制取绝对值，方向由真实加载决定。

`Saved lane` 仅表示参数已写入，不代表准确率通过。逐路重复加载/卸载、检查不同已知重量和托盘中心/边缘偏载，记录误差、回零与串扰，再做真实商品取放和网络断线恢复；顺序与记录要求见 [验收](VALIDATION.md)。USB 网页的“设为零点”只调整本次原始计数显示，不能代替这里写入 `calibration.json` 的克数校准。

放好网页中登记数量的商品，核对重量，再复制 `main.py` 并重启。启动时不会自动去皮。首次使用需要网络校时；断网后的正常运行依赖 RTC。冷启动且时钟无效时会停机提示，不生成虚假时间。

```powershell
.\.venv\Scripts\python.exe -m mpremote connect COM5 fs cp firmware/main.py :main.py
.\.venv\Scripts\python.exe -m mpremote connect COM5 reset
```

串口可查看 `Queued`、`Synced`、待传条数和当前基线。每次取放后至少保持 1 秒稳定。五个稳定样本、中值、2.5 g 窗口、最小变化 `max(8 g, 10% item weight)` 是初始参数，需要实测调整。

## 故障恢复

- 网络错误：保留事件，指数退避重试；不要手动删除队列文件。
- 序号/基线/revision 冲突：停止托盘操作，导出服务器记录和设备两个 state 文件，先恢复最后一致配置再补传。不要跳过拒绝事件。
- 双槽文件一个损坏：自动读取另一个完整版本；重发由服务器去重。两个都损坏时停止，不静默清零。
- 队列上限默认 64 条；满后暂停采样，但上传任务继续。停止使用托盘，待补传完毕后核对实际库存、重设基线并重启。不会自动恢复采样；停止期间的多次操作无法可靠重建。
- 任一已配置传感器超过 3 秒无样本时暂停采样并输出故障，已排队事件继续上传。恢复接线后核对基线再重启。
- 更新商品或校准：先排空队列、处理待确认记录，停止设备，再设置网页基线、重新同步配置并重启。
- HTTPS：配置真实域名及 `ca.der`，设置 `allow_http=false`。必须保持证书验证和正确时钟；不要通过关闭验证解决 TLS 错误。

12/2 已在 Mac 完成 MicroPython 烧录并进入 REPL；用户确认补好 VIO 且在 L 档读到变化的原始值，见 [验证记录](TEST_RESULTS.md)。目前没有完成机械固定、重复加载/卸载和克数校准，用户也尚未回报 Mac + QT Py 的 USB 网页串流成功。引脚实际连通、HX711 脉冲时序、内存余量、NTP/TLS、无线环境、Flash 掉电行为尚未完成仪器或完整实物验证。MicroPython DNS 查询可能阻塞采样事件循环，需要在实际断网条件下测量。软件测试不代替这些检查。
