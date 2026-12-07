# Smart Pantry 一键启动与校准指南（QT Py Dual A+B 版）

以后不需要再手动激活 conda、查 IP、改端口或反复复制粘贴 `mpremote` 命令——直接双击根目录的 **`pantry.cmd`**（Mac 运行 `./pantry.sh`）即可在同一个菜单里完成全部操作。

---

## 一、核心文件说明

| 文件 | 作用 |
|---|---|
| `pantry.cmd` / `pantry.sh` | **唯一入口**：自动定位 Python 环境（`.venv` / `aiot`）并启动控制中心 |
| `tools/pantry_ctl.py` | 自动识别 QT Py 串口、自动探测电脑局域网 IP、同步网页配置、部署固件、备份校准 |
| `firmware/measure_cal.py` | 板端交互式双通道（`A + B`）校准、空盒去皮与实时称重小程序 |
| `firmware/hx711.py` | 支持 `A (128)` / `B (32)` 通道切换与非阻塞采样（兼容 `RATE = H` 80 SPS） |
| `firmware/sampling.py` & `main.py` | 双通道非阻塞采样、抗碰撞防误触发与自动重连上传主程序 |
| `firmware/calibration.json`（板内） | 存在 QT Py Flash 里的物理标定与去皮零点（**部署固件时不会覆盖**） |
| `firmware/calibration_backup.json` | 本机备份文件（已加入 `.gitignore`，不会上传 GitHub） |

---

## 二、日常使用 3 步走（双击 `pantry.cmd`）

1. **按 `[1]` 启动网页服务**
   - 自动用 `firmware/config.json` 里的 Token（首次会自动生成）在新窗口启动 `8765` 服务，并自动打开浏览器 `http://127.0.0.1:8765`。
   - 如果是首次使用或更换了商品：在网页 **Products & labels** 填好单件毛重和当前件数，建议打开 **Overview → Zero-Friction Auto-Log**。
2. **按 `[3]` 一键同步网页商品与当前局域网 IP**
   - 自动从本地服务拉取最新 `revision`、`baseline_g` 和 `unit_g`，自动填入当前电脑 IPv4，并保留板子验证过的引脚配置（未填 Wi-Fi 时会引导填写）。
3. **按 `[4]` 一键部署并打开串口实时监控**
   - 自动同步最新配置 → 自动找到 QT Py 串口 → 上传全部运行时固件（不覆盖板内 `calibration.json`）→ 自动重启并打开实时日志。
   - 看到 `Rack ready` 即可直接拿走、2 分钟内放回自动抵消、或补放 restock。按 `Ctrl+X` 退出监控窗口。

*(熟练后也可以直接在终端一行跑：`.\pantry.cmd server`、`.\pantry.cmd sync`、`.\pantry.cmd deploy`、`.\pantry.cmd logs`。)*

---

## 三、首次组装校准流程

1. 把两块 HX711 的 **`RATE` 拨片都拨到 `H`**（80 SPS，响应更快）。
2. 双击 `pantry.cmd`，按 **`[2]` Calibrate / Tare Load Cells on QT Py**（自动传小程序并进入 REPL）。
3. 若主程序正在跑先按 `Ctrl+C` 回到 `>>>`，输入：
   ```python
   import measure_cal; measure_cal.start()
   ```
4. 依次完成：`[1]` 诊断 → `[2]` 标定 A 通道 → `[3]` 标定 B 通道 → 放上空盒按 `[4]` 整机去皮 → `[5]` 验证前/中/后总重。
5. 按 `Ctrl+X` 退出 REPL 后，提示备份时直接回车即可自动保存 `firmware/calibration_backup.json`。

---

## 四、常见问题一键处理

| 场景 | 在 `pantry.cmd` 里按什么 |
|---|---|
| 换了 Wi-Fi / 热点，电脑 IP 变了 | 按 **`[8]`** 改 Wi-Fi，再按 **`[4]`**（会自动刷新当前局域网 IP 并重启板子） |
| 清空/重设了网页数据库或商品基线，报 `409` / 序号冲突 | 先按 **`[7]`** 清空板子离线队列 `state.json`，再按 **`[4]`** 重新同步部署 |
| 只想看一眼板子现在的实时重量日志 | 按 **`[5]`** 直接打开监控（不重新上传文件） |
| 换了新 QT Py 或不小心擦了 Flash | 按 **`[6]` → `r`** 一键把电脑上的 `calibration_backup.json` 恢复回板子 |
