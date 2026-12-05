# Smart Pantry Rack

Group 24 · EECSE4764 · Fall 2026

三路称重库存、标签照片录入、食用确认、营养统计、ntfy 手机提醒和断网补传。Gemini 可读取营养标签，并用已确认的记录解释提醒。Mac 与 Windows 共用服务器、网页和模拟器。单路 USB 诊断可以显示未校准的真实传感器变化量。

**当前交付：2026-12-02。下一阶段是机械组装 → 已知重量校准 → 重复称重 → 三路及网络联调。** 原始读数已在用户的 Mac/开发板上出现；USB 网页代码已做软件验证，用户端实物网页结果尚待确认。还没有可打印 CAD/STL、克数精度或完整三路实测结论。详见 [项目状态](PROJECT_STATUS.md) 与 [变更记录](CHANGELOG.md)。

**2026-12-02 接线勘误：Adafruit HX711（5974）的 VIN 和 VIO 都接 QT Py 3V。旧版“四根跳线、VIO 留空”指引有误，请先按 [VIO 补线说明](docs/WIRING_CORRECTION.md) 断电补上第五根线；背面焊桥不用重焊。用户已确认补线并在 L 档读到变化的原始值；机械固定、重复加载/卸载和克数校准仍待完成。**

## 从这里开始

| 要做什么 | 打开哪个文件 |
|---|---|
| Mac 从解压开始安装、启动网页和 USB | **[Mac 安装与运行](docs/SETUP_MAC.md)** |
| Windows 从解压开始安装、启动网页和 USB | **[Windows 安装与运行](docs/SETUP_WINDOWS.md)** |
| 第一次拿到项目、了解进度和分工 | [队友上手说明](docs/TEAM_START_HERE.md) |
| 排针已焊，刚拆封的新板怎么烧录、接线和读第一路 | **[12 月 2 日单路测试](docs/FIRST_SENSOR_TEST.md)** |
| 用 Mac 安装工具、烧录和测试 | [Mac 操作步骤](docs/MAC_FIRST_TEST.md) |
| 在网页上看单路 HX711 的真实读数和按压曲线 | [USB 实时传感器](docs/USB_LIVE.md) |
| 不会焊接、不会接线，照步骤搭第一路 | **[组装、焊接、接线：一步一步做](docs/BUILD_STEP_BY_STEP.md)** |
| 看全部材料、借工具清单、无传感器 USB/联网测试 | [材料与组装安排](docs/ASSEMBLY.md) |
| 快速查三路引脚、固件上传、校准和故障恢复 | [接线与固件速查](docs/HARDWARE.md) |
| 确认打印件要量什么、设计什么 | [打印与机械安装清单](mechanical/README.md) |
| 做实物实验、记录结果 | [验收步骤](docs/VALIDATION.md) · [空白实验表](docs/templates/physical-trials.csv) |
| 运行自动测试、逐项检查网页功能 | **[测试操作手册](docs/TESTING.md)** · [验证记录](docs/TEST_RESULTS.md) |
| 看接口、部署和课程要求 | [API](docs/API.md) · [部署](docs/DEPLOYMENT.md) · [课程对应与时间](docs/COURSE_MAP.md) |
| 上传 GitHub、交接代码 | [上传与协作说明](docs/SHARING.md) |
| 找其他说明或早期材料 | [完整文档索引](docs/INDEX.md) · [Proposal 与采购材料](reports/README.md) |

## 快速启动

仅运行网页需要 Python 3.10+，无需第三方 Python 包或 Node.js。先解压，进入能直接看到 `run.py` 的目录。Mac：

```sh
python3 run.py --mode demo
```

Windows CMD 或 PowerShell：

```cmd
python run.py --mode demo
```

打开 **http://127.0.0.1:8764**。默认 demo 模式，预装三种虚构示例商品。Windows 可双击 `start.cmd`；若 Python 不在 PATH，先设置 `PANTRY_PYTHON` 为 Python 可执行文件路径。USB 工具请按上方平台说明安装到 `.venv`，并用同一个环境启动服务。

操作顺序：**Take one → Confirm consumed**。库存先减少，确认后才增加营养；**Put one back / refill → Returned item** 可关联尚未食用的取出记录。**Go offline → Take one → Reconnect & sync** 演示断网排队。`Test small noise` 不应产生事件。

## 模拟演示与手机提醒

1. 在 iPhone 的 ntfy App 订阅测试 topic，电脑用同一个 `NTFY_TOPIC` 启动服务。到 **Preferences → Phone reminders → Send test notification** 试收。手机可用 Wi-Fi 或蜂窝网络。[ntfy 设置步骤](docs/DEPLOYMENT.md#ntfy-手机提醒)
2. 在 **Preferences** 把咖啡因演示上限设成 **200 mg**，截止时间设成纽约时间 **15:00**。热量和糖也有可选的每日上限。
3. 在 **Overview → Try the rack** 选 **Cold brew**，点 **Take one**，再确认食用。用下午 3 点前的操作演示时，第一瓶累计 **120 mg**，第二瓶累计 **240 mg**，手机提示超过 **40 mg**。如果下午 3 点或之后确认第一瓶，也会收到时间提醒。
4. 到 **Daily intake → Intake by product** 查看每样商品的热量、糖、咖啡因和已知合计占比。未标出的数值保持未知。配置 `GEMINI_API_KEY` 后，通知可附上一句解释，说明本次确认如何改变合计并触发提醒。[Gemini 配置](#标签照片)

拿到实际商品后，在 **Products & labels** 为每条货道填写商品资料、整件连包装的重量和当前件数。可以拍标签生成草稿，核对后保存，也可以手动录入。完成托盘组装和 HX711 校准后，在教室网络联测真实取出、网页库存和手机通知。[硬件联测](docs/HARDWARE.md)

## 三种运行方式

| 方式 | 数据来源 | 用途 |
|---|---|---|
| `--mode demo` | 模拟商品、模拟取放 | 测网页、规则、提醒、确认食用和补传逻辑 |
| `--mode demo --usb-port 实际端口` | 顶部 USB 面板为真实 counts；下面库存仍为模拟 | 组装前观察按压变化、零点和断线；不以 counts 计算库存 |
| `--mode hardware` | 校准后的设备事件 | 组装校准完成后使用，独立数据库、需配置商品与设备 |

Mac USB 端口例 `/dev/cu.usbmodem1301`，Windows 例 `COM5`；都必须按 `python -m mpremote connect list` 的结果替换。USB 模式需板上已有 `hx711.py`，电脑装有 `mpremote`；运行 RAM 临时脚本，无需重新刷机。变化量以千计数显示，**不是克数**。

![USB 实时面板与库存网页](docs/images/usb-live-preview.png)

上图是浏览器验证截图，USB 曲线使用测试数据展示界面；不是实物精度或实时硬件验证证据。

## 功能与边界

- 三路独立商品与校准；单件至少 20 g。软件净重量量程为 0–5000 g；实物必须另计托盘自重，满足传感器及打印支架的承重限制。按完整包装的实际重量估计件数，异常重量要求人工复核。
- 每份、每 100 g、每整件营养换算；未知字段保持未知，不默认为零。
- 拍照提取后必须人工核对；咖啡因未知时不能自动推测。
- 食用量支持小数，例如 `0.5` 件；一次确认结清这次取出，其余部分不计入营养。
- 放回需匹配同商品、同数量、尚未食用的取出。部分放回、混放商品或开封后重新上架需人工核对和重设基线。
- SQLite 审计记录、CSV 实验模板、JSON 导出；库存与摄入分开存储。
- 队列持久化、序号校验、幂等上报、断点重传。队列满时停止使用托盘并恢复网络。
- 网页显示低库存、咖啡因时间和营养超限提醒。启用 [ntfy 手机提醒](docs/DEPLOYMENT.md#ntfy-手机提醒) 后，手机也会收到取出、待检查的重量变化和确认食用后的摄入摘要。
- GitHub 用于托管源码。此 Python API 网页需要单独运行服务。

## 标签照片

在服务器终端设置环境变量，再启动服务：

```powershell
$env:GEMINI_API_KEY = "your-key"
$env:GEMINI_MODEL = "gemini-3.5-flash-lite"
python run.py
```

macOS/Linux 使用 `export GEMINI_API_KEY="your-key"`。没有 key 时手工录入完整可用。照片限 JPEG/PNG、1 MB；仅点击 **Read label photo** 时发送至 Gemini。本应用不保存照片，key 不发送到浏览器。模型可通过环境变量替换。

## 手机与实物模式

```powershell
$env:PANTRY_TOKEN = "replace-with-a-random-token-at-least-16-characters"
python run.py --mode hardware --host 0.0.0.0 --port 8765
```

手机与电脑连同一可信网络，访问 `http://电脑局域网IP:8765`，输入 token。这里用 8765，避免与 8764 的 demo 冲突。允许系统防火墙中的专用网络访问。真实模式使用独立 `data/hardware.db`，没有示例食品和模拟入口。先在网页配置商品与当前件数，再同步设备配置、完成校准。见 [接线与固件](docs/HARDWARE.md)。

HTTP 仅用于可信局域网调试。远程演示应通过 HTTPS 反向代理；详见 [部署](docs/DEPLOYMENT.md)。这是单用户课程原型，不提供多用户权限管理。

## 验证

```sh
python -m unittest discover -s tests -v
node --test tests/ui_state.test.cjs
python tools/validation.py --template data/physical-trials.csv
```

Windows 软件验证已通过 **59 项 Python 测试和 3 项网页状态测试**。已实测模拟取出的 iPhone 锁屏通知、FDA 标签样本的 Gemini 识别，以及 Gemini 超限解释经 ntfy 发布。Python 测试使用临时数据库和本机 HTTP 服务。网页状态测试另需 Node.js 18+。

实际商品样本、HX711 校准和教室网络下的端到端联测仍待完成。100 次合成动作检验检测算法逻辑。填完实物实验 CSV 后可用 `--score` 统计，见 [实验步骤](docs/VALIDATION.md)。

## 目录

| 路径 | 内容 |
|---|---|
| `pantry/` | API、库存/营养规则、SQLite、标签提取、摄入解释、ntfy 通知、模拟器 |
| `web/` | 响应式网页，无外部 CDN |
| `firmware/` | ESP32-S3 MicroPython、HX711、校准、持久队列、HTTP(S) |
| `data/` | 本地运行数据和下载的烧录固件；共享包只包含目录说明 |
| `tests/` | 行为、接口和设备公共逻辑测试 |
| `tools/` | 配置同步与实验记录 |
| `docs/` | 队友上手、逐步组装、接线、API、课程对应、验收 |
| `mechanical/` | 打印前测量和机械交接要求；目前没有可打印模型 |
| `reports/` | 已有 Proposal PPTX、采购 PDF 与历史预览图，非最终实测报告 |
| `.github/workflows/` | GitHub 上传后的 macOS/Windows 自动测试配置；实际运行结果看 Actions |

数据库和密钥配置不随源代码打包。备份时保留数据库与设备 `state.json.0/1`；不要只清空一边。更换产品前先停止操作、补传完毕、处理待确认记录，再重设基线并同步设备配置。

从已有 Mac 工程换到此完整包时，保留原工程作为本地备份；新目录重新建立 `.venv`。需要继续原库存时单独迁移自己的 `data/`，不要上传它。GitHub 上传方式见 [SHARING](docs/SHARING.md)。
