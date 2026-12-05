# 测试操作清单

先按 [Mac 安装说明](SETUP_MAC.md) 或 [Windows 安装说明](SETUP_WINDOWS.md) 建好 `.venv`。以下命令都在包含 `run.py` 的项目根目录运行。实际执行结果记到 [验证记录](TEST_RESULTS.md)；本页是步骤，不代表项目已经通过所有实物测试。

## 1. 自动测试：电脑软件

Mac：

```sh
./.venv/bin/python -m unittest discover -s tests -v
node --test tests/ui_state.test.cjs
node --check web/app.js
node --check web/live_sensor.js
```

Windows PowerShell：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
node --test tests/ui_state.test.cjs
node --check web/app.js
node --check web/live_sensor.js
```

Python 测试使用临时数据库、本机 HTTP 服务和测试子进程，覆盖库存规则、营养换算、序号/重复上报、队列恢复及 USB 数据处理。网页状态测试另需 Node.js 18+；运行网站本身无需 Node。保留命令末尾的通过/失败汇总及运行环境，失败时同时保留 traceback。

这些测试没有读取真实 HX711，也没有请求真实 Gemini；测试通过不能换算成称重准确率、实物网络可靠性或图片识别准确率。

## 2. 网页手动检查：纯 demo

先停止旧网页服务，用一个**尚不存在**的数据库名称开始本次测试。示例为 `data/check-demo-01.db`；重复测试时换成 `check-demo-02.db` 等，不删除原数据。

Mac：

```sh
./.venv/bin/python run.py --mode demo --db data/check-demo-01.db
```

Windows PowerShell：

```powershell
.\.venv\Scripts\python.exe run.py --mode demo --db data/check-demo-01.db
```

打开 http://localhost:8764，确认页面标有 **Demo · synthetic data**。新数据库有 Cold brew 4 件、Oat bar 6 件、Sparkling tea 3 件；下面的取放步骤使用 **Try the rack → Lane 1 · Cold brew**。本表全是软件模拟，不需要接开发板。

| 检查 | 操作 | 预期行为与留存证据 |
|---|---|---|
| 取出与食用确认 | 点 **Take one**，截图；再点该条 **Confirm consumed**，保留默认 1 件，点弹窗 **Confirm** | 库存先从 4 降到 3，营养此时不变；确认食用后新增 15 kcal、0 g sugar、120 mg caffeine。留存确认前后截图与 Activity 记录。 |
| 未食用放回 | 再点 **Take one**，不要确认食用；点 **Put one back / refill**，在新增记录上点 **Returned item**，选刚才的取出记录并 **Confirm** | 库存先 3→2，再 2→3；取出和放回关联，营养不增加。Activity 可见关联状态。 |
| 低库存提醒 | **Preferences** 中将 **Low-stock reminder at this many items** 设为 3，点 **Save preferences**，回 Overview | Cold brew 在 3 件时显示 **Low stock**，提醒区域出现 low stock 文本。配置 ntfy 后，取出并达到阈值时，手机通知也会提示低库存。检查后可改回 1。 |
| 咖啡因时间提醒 | **Preferences** 中把 **Caffeine cutoff · New York time** 设为 `00:00` 并保存，回 Overview | 出现 **Past your caffeine cutoff** 文本。判断依据是纽约当地时间，不是咖啡因剂量，也不要求先喝咖啡。检查后恢复原设置。 |
| 模拟断线补传 | 点 **Go offline**，再点一次 **Take one**；记录队列数量和库存；点 **Reconnect & sync** | 离线时队列增加，网页库存暂不减少；重连后库存只减一次、出现一次取出记录，队列归零。截图队列前后状态；这不等同于真实 Wi-Fi 断网测试。处理该待确认记录后再改商品配置。 |
| 小噪声 | 记录 Activity 和库存，点 **Test small noise** | 提示 **Small noise produced no stock event.**；库存和事件数量不变。 |
| 刷新与重启持久化 | 记录库存、营养和 Activity，刷新页面；再用 Control/Ctrl+C 停服务，用**同一条命令和同一个数据库**重启 | 已保存库存、确认记录和营养仍在。刷新/重启不是清空数据；不要换成另一个数据库来做这项比较。 |
| 导出 | **Activity → Export records** | 下载 `pantry-records-日期.json`，包含 lanes、events、intake、devices、meta。保留此文件作复核；截图不是原始记录的替代品。 |
| 手工商品标签 | 先处理完所有待确认记录，再去 **Products & labels** 选 Lane 3，填商品名、包装总重量、当前件数、营养基准和数值；勾选核对框，点 **Save product & baseline** | Overview 更新对应商品和基线；未列出的营养字段留空，后续确认食用时保留 unknown 提示，不冒充已知为 0。此操作会改变该路基线，所以放在取放测试之后。 |
| 可选照片识别 | 配好服务器 `GEMINI_API_KEY` 后，在 **Products & labels** 选择小于 1 MB 的 JPEG/PNG，再点 **Read label photo** | 返回可编辑草稿，仍需逐项核对并勾选后保存。缺 key 时手工录入仍可用。对照原包装记录识别错误；不要只凭请求成功写“识别准确”。 |

营养区日期选当天，避免因为查看历史日期而误以为确认食用没有生效。标签 key 的设置方法见 [README](../README.md)。

### 用实拍核对标签识别

找至少三张清晰的包装图，覆盖按份、按 100 g，以及未标咖啡因的情况。拍照时同时保留营养表的列标题和单位。按 [README](../README.md#标签照片) 设置 `GEMINI_API_KEY` 后重启服务器，在 **Products & labels → Read label photo** 逐张测试并记录结果。

| 核对项 | 通过条件 |
|---|---|
| 数值和单位 | 草稿的热量、糖与咖啡因与所选列一致，分别按 kcal、g 和 mg 比较。 |
| 基准与换算 | 草稿选对每份或每 100 g；核对份数或净重后保存并确认一整件，每件营养与手算一致。 |
| 未知与人工核对 | 未印咖啡因的样本该字段留空。上传只返回草稿，网页库存要到核对并保存后才改变。 |

分别保留包装原图、保存前草稿和逐字段的实际结果。自动化测试使用模拟 Gemini 响应，可核对接口、字段和保存流程。真实识别效果按实拍结果记录。

## 3. USB 实时面板：需要真实开发板与 HX711

按 [USB 实时读数指南](USB_LIVE.md) 运行带 `--usb-port` 的服务，并退出其他 REPL/串口程序。当前项目尚未收到用户对 **Mac + 开发板 + 网页** 整条 USB 链路成功运行的确认；以下五项要由实际连接设备的人填写结果。

| 检查 | 操作 | 预期行为与证据 |
|---|---|---|
| 连接与单位 | 保持承重端无额外压力，等前 10 个有效读数 | 状态变为 **采集中**，原始计数与曲线更新；大数字为 `(raw − zero) ÷ 1000`，单位为千计数，不能写成 g。截图端口命令和面板。 |
| 设零 | 姿势保持不变、松开承重端约 2 秒，点 **设为零点** | 零点更新为最近 10 个有效样本的均值，当前变化量接近 0，可有波动。记录零点和静置范围；手持状态不用于精度验收。 |
| 按压响应 | 轻压正确的承重端约 2 秒、松开约 2 秒，重复 3 次，避免碰导线 | 数字和曲线随操作改变，方向可能为正或负。录下操作时间与曲线，检查是否有对应的三个变化；不把“有数字”当成称重准确。 |
| 数据中断与恢复 | 保持网页服务运行，拔掉 USB；记录状态后重新插回，停服务、查新端口并重启 | 面板应显示异常或数据过期，当前数字变为 **—**，不能把旧值当新值；重启后重新采集。拔线会造成自动退出或端口变号，当前实现不承诺自动重连。 |
| 与模拟库存隔离 | 记录下方库存、营养和 Activity，按压传感器、设零后再比较 | USB 面板变化，下方 demo 库存/营养/事件不变；其取放仍由 **Try the rack** 按钮触发。保留前后截图或 JSON。 |

本表只能验证实时变化链路。正式重量、取放件数和网络联动，继续做下面的实物验收。

## 4. 组装后的实物验收

按 [实物验收顺序](VALIDATION.md) 完成固定、空盘去皮、已知重量校准、重复加载/卸载、漂移/偏载/相邻通道测试，再测真实取放和离线恢复。使用 [空白实物实验表](templates/physical-trials.csv) 留存原始结果，不预填通过；评分工具拒绝把尚未观察的空白记录算成准确率。

测试记录至少写清日期、操作者、系统、代码提交号、通道、接线/装配版本和实际结果。保存照片/录像、原始 CSV 与 API 导出，并区分 **软件模拟**、**USB 原始读数** 和 **校准后实物称重**。
