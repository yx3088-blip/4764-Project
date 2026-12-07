# Smart Pantry Rack

Group 24 · EECSE4764 · Fall 2026

Smart Pantry 用称重记录商品取放，将库存与营养摄入分开管理，并通过 ntfy 发送手机提醒。网页包含 **Today、Calendar、My Pantry、Timeline、Settings**；支持手动标签录入、可选的 Gemini 标签识别、确认食用、营养统计和记录导出。

**当前版本：2026-12-07。推荐实物方案是一个托盘、两根 load cell、同一块 HX711 的 A/B 两路，通过 USB 连接 Mac。** 网页支持双路读数、总克数校准、校准保存与恢复，以及真实取放到库存和手机通知的联动。请从 **[USB 实物启动与验收指南](docs/USB_INVENTORY.md)** 开始。

用户已完成装配，反馈克数大致正常、手机测试通知已收到，并确认更新后的功能可用。完整软件测试通过；正式称重精度、长时间漂移和 100 次实物动作的量化结论仍需记录。详见 [项目状态](PROJECT_STATUS.md)、[验证记录](docs/TEST_RESULTS.md) 和 [变更记录](CHANGELOG.md)。

## 从这里开始

| 要做什么 | 文档 |
|---|---|
| 使用当前双传感器托盘、保存校准、联动真实库存与手机通知 | **[USB 库存与通知指南](docs/USB_INVENTORY.md)** |
| 了解 A/B 读取、左右两点校准和接线 | [双传感器 USB 说明](docs/DUAL_LOADCELL_USB.md) |
| Mac / Windows 安装 Python 和串口工具 | [Mac 安装](docs/SETUP_MAC.md) · [Windows 安装](docs/SETUP_WINDOWS.md) |
| 新板烧录、焊接和首次接线 | [首次传感器测试](docs/FIRST_SENSOR_TEST.md) · [逐步组装](docs/BUILD_STEP_BY_STEP.md) |
| 核对 VIN / VIO 供电 | [供电勘误](docs/WIRING_CORRECTION.md) |
| 查看原独立 Wi-Fi 三路方案 | [接线与固件](docs/HARDWARE.md) |
| 记录实物误差、数量识别和延迟 | [验收说明](docs/VALIDATION.md) · [实验表](docs/templates/physical-trials.csv) |
| 运行软件测试 | [测试操作手册](docs/TESTING.md) · [验证记录](docs/TEST_RESULTS.md) |
| 部署、接口和 GitHub 交接 | [部署](docs/DEPLOYMENT.md) · [API](docs/API.md) · [协作说明](docs/SHARING.md) |
| 查看装配要求、历史方案和其他资料 | [机械说明](mechanical/README.md) · [Reports](reports/README.md) · [文档索引](docs/INDEX.md) |

旧文档中标为 12 月 2 日的单路 USB 诊断说明保留作历史参考；当前 USB 校准和库存联动以新指南为准。

## 快速打开网页

仅运行网页需要 Python 3.10+，不需要第三方 Python 包或 Node.js。在包含 `run.py` 的目录运行：

```sh
# Mac / Linux
python3 run.py --mode demo
```

Windows 使用 `python run.py --mode demo`，或双击 `start.cmd`。打开 **http://127.0.0.1:8764**，保持服务终端运行。

默认 demo 有示例商品。模拟取放入口在 **Today → Try the Rack → − Take 1**。关闭 **Passive Auto-Log** 时，库存先减少，确认食用后才计入营养；开启时正常取出直接记入摄入。模拟断网按钮只演示软件事件队列，不代表真实 USB 断线期间可以重建取放。

## 连接当前实物托盘

HX711 的 **VIN 和 VIO 都接 QT Py 3V，GND 共地，DATA 接 A0/GPIO18，SCK 接 A1/GPIO17，RATE 为 L**。两根传感器共用 E+/E−，信号分别接 A+/A−、B+/B−；改线前拔 USB。

在项目目录创建并激活 Python 环境；已创建时只需激活：

```sh
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install mpremote
python3 -m mpremote connect list
```

端口以查询结果为准，下面仅为示例。首次使用双通道版本时先上传驱动，再启动服务；上传前关闭其他串口工具：

```sh
python3 -m mpremote connect /dev/cu.usbmodem1301 fs cp firmware/hx711.py :hx711.py
python3 run.py --mode demo --usb-port /dev/cu.usbmodem1301
```

已运行 MicroPython 的板子不用重新刷机。网页在 **Today → USB 双传感器** 显示两路计数；完成左右两点校准后才显示总克数。A、B 的增益不同，原始计数不能直接相加。

完整校准自动保存到本地 `data/usb_calibration.json`（自定义数据库时在数据库目录）。刷新、关闭浏览器或重启服务会恢复保存的空载零点和系数，启动时不会把已有货物当成空载去皮。只需在更换硬件、调整安装或精度异常时重新校准；空托盘小幅漂移可用“空托盘归零”更新零点并保留系数。

在 **My Pantry** 填写实际商品的整件毛重和当前件数，放上对应数量的商品，再到 **真实称重 → 库存与手机提醒** 选择一个货道并启用联动。每次取放后手离开、等待约 6 秒的稳定样本；库存更新后使用已有通知队列。两根传感器共同称一个托盘，只绑定一个货道。

首次启用、重启和恢复连接时都会核对实际重量与库存基线。服务停止或 USB 断线期间的动作不会被自动猜测；不一致时暂停并要求人工核对。具体操作、故障恢复和更新方式见 [USB 指南](docs/USB_INVENTORY.md)。

## 手机提醒与测试

1. 手机安装 ntfy 并允许通知，订阅自己的测试 topic。电脑在启动服务的同一个 Terminal 设置同名 `NTFY_TOPIC`；默认服务器是 `https://ntfy.sh`。详细环境变量见 [ntfy 设置](docs/DEPLOYMENT.md#ntfy-手机提醒)。
2. 网页进入 **Settings → Phone alerts (ntfy) → Send test alert**。用户已确认此测试通知可在手机收到。
3. 测试独立取出通知时关闭 **Passive Auto-Log**。启用 USB 货道联动后拿走真实商品，或者在未绑定的模拟货道点击 **− Take 1**，核对库存与手机消息。
4. **Confirm consumed → Confirm** 后发送该日摄入摘要；如果开启 Auto-Log，正常取出直接发送摄入摘要。已有咖啡因、热量、糖的每日上限与咖啡因时间提醒沿用摄入记录逻辑。

电脑联网时，已写入库存的通知通过持久队列重试。手机不必与电脑连接同一 Wi-Fi。公共 topic 用于测试；实际个人饮食信息应使用受访问控制的 topic。

**自定义 Automation Rules 的 Phone Push / Banner + Push 选项目前尚未接入发送执行器。** 它们的配置或网页状态变化不能当成自定义推送已实现；测试通知、库存取出与摄入摘要是已经实现的通知路径。

## 运行方式与边界

| 方式 | 数据来源与用途 |
|---|---|
| `--mode demo` | 示例商品与模拟按钮，用于网页和业务演示 |
| `--mode demo --usb-port 实际端口` | USB 面板是真实 A/B 数据；校准并显式绑定后，所选货道由实物取放驱动，其他货道仍可模拟 |
| `--mode hardware --usb-port 实际端口` | 独立硬件数据库，无示例商品；先配置实际货道，再校准或恢复参数并启用 USB 绑定 |
| `--mode hardware` + 独立 Wi-Fi 固件 | 原三路原型：每块 HX711 的 A 通道对应一个货道，按原硬件指南配置设备上报 |

- 当前 USB 改动不把独立 `main.py` 改成 A/B 总重方案。`main.py` / `sampling.py` / `calibrate.py` 的三路原型应单独验证，不使用它的旧单路校准程序替代网页 A/B 校准。
- 三个商品货道由软件支持；当前用户装配和反馈对应一个双传感器托盘，不代表三路整机已完成验收。
- 单件至少 20 g，软件净重量范围为 0–5000 g。机械承重另需计入托盘和附件；两根传感器不自动意味着任意位置都可承受额定值之和。
- 同一托盘先放同款完整包装商品。开封后放回、混放或不符合整件数量的变化需人工核对，不能自动推算食用量。
- 库存与摄入分开保存；正常放回需要按网页流程关联尚未食用的取出。未知营养字段保持未知，不默认为零。
- USB 故障、过期或饱和时停止创建新事件；异常或无法匹配件数的重量变化要求检查。独立 Wi-Fi 队列补传与 USB 断线恢复是不同路径。
- GitHub 托管源码，Python 服务需要单独运行。当前是单用户课程原型，不提供多用户权限管理。

## 标签照片与远程访问

没有 Gemini key 时，手工录入可用。需要照片识别时，在启动服务的终端设置 `GEMINI_API_KEY`，可选设置 `GEMINI_MODEL`（当前默认 `gemini-3.5-flash-lite`）。识别草稿必须人工核对，尤其是每份、每容器与咖啡因信息。

手机访问网页需在同一可信网络用 `--host 0.0.0.0` 启动并配置 `PANTRY_TOKEN`，然后访问电脑局域网 IP 和对应端口。互联网远程访问需 HTTPS 部署，见 [部署说明](docs/DEPLOYMENT.md)。仅接收 ntfy 手机通知无需把本地网页对互联网开放。

## 验证与实物记录

```sh
python3 -m unittest discover -s tests -v
node --test tests/ui_state.test.cjs
python3 tools/validation.py --template data/physical-trials.csv
```

2026-12-07 当前版本通过 **100 项 Python 测试、3 项网页状态测试和无头浏览器合成数据检查**。测试覆盖 HX711 通道选择、持久校准、重启基线、稳定取放、异常与重复事件、库存和通知队列。浏览器和软件测试不替代实物计时、电气检查或精度测量。

用户反馈克数大致正常、测试通知已收到、更新功能可用。尚未收到正式 100 次实物动作及完整误差统计，因此不宣称达到 proposal 的 95% 目标。按 [验收说明](docs/VALIDATION.md) 保存原始记录，再用 `--score` 统计；模拟数据必须单独标记。

## 目录与交接

| 路径 | 内容 |
|---|---|
| `pantry/` | API、USB 采集与库存桥接、库存/营养、SQLite、标签识别和通知 |
| `web/` | 新版响应式网页及 USB 实物控制面板 |
| `firmware/` | MicroPython HX711 驱动、USB RAM 采样脚本、独立 Wi-Fi 三路原型 |
| `data/` | 本地数据库和校准等运行数据；源码包只保留目录说明 |
| `tests/` | 行为、API、设备与 USB 回归测试 |
| `tools/` | 设备配置、实验统计与源码打包 |
| `docs/` | 当前 USB 指南、平台安装、历史接线、验收与交接文档 |
| `mechanical/`、`reports/` | 机械要求、已有方案与采购资料；正式报告需使用实际照片和数据 |

源码包供用户自行上传 GitHub，本次未代为推送。数据库、校准文件、密钥、个人健康数据、设备队列和 `.venv` 不应上传。升级前备份，迁移时保留自己的 `data/`；使用独立 Wi-Fi 设备时还要备份设备的 `state.json.0/1`，不要只清空一边。
