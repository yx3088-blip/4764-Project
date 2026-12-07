# 2026-12-07 上传 GitHub：USB 双传感器、库存通知与持久校准

本包基于 `yx3088-blip/4764-Project` 的 `dongming/develop`，基础提交 `1a8f12c`。本次已整理源码和文档，没有代替你推送 GitHub。功能代码与已交付、用户确认可用的库存联动版本一致。

## 推荐：上传到现有 dongming/develop 分支

1. 解压 `SmartPantry_GitHub_Upload.zip`。包内最外层是 `.gitignore`、`README.md`、`UPLOAD_GUIDE.md` 和 `Group24_Smart_Pantry_GitHub/`。
2. 打开 https://github.com/yx3088-blip/4764-Project/tree/dongming/develop ，确认分支选择器为 `dongming/develop`，当前路径是仓库根目录。
3. 点击 **Add file → Upload files**，拖入解压目录里面的上述文件和项目文件夹。不要上传 ZIP 本身，不要额外套一层 `SmartPantry_GitHub_Upload` 文件夹，也不要把项目内部文件扁平化到仓库根目录。
4. Mac Finder 按 **Command+Shift+.** 显示隐藏文件，一起上传 `.gitignore`。这里没有 `.github/`、`.gitattributes` 或 `.env.example`，不需要寻找不存在的文件。
5. 提交说明建议：`Add dual-load-cell USB inventory alerts and persistent calibration`。
6. 提交后核对这些文件：`pantry/usb_inventory.py`、`pantry/usb_calibration.py`、`docs/USB_INVENTORY.md`（均在项目子目录内）。这些是与旧版区别的重要文件。

如果队友已经在该分支提交了新改动，先比较冲突再合并；不要用旧快照覆盖队友的新工作。

## 清理分支中原来已上传的运行数据

基础分支已跟踪下面两个运行数据文件。新包不含它们，但网页上传新文件不会自动删除旧文件：

- `Group24_Smart_Pantry_GitHub/data/demo.db`
- `Group24_Smart_Pantry_GitHub/data/apple_health.json`

先保留自己电脑上的文件，再在 GitHub 分支中删除这两项，只保留 `data/README.md`。这不会删除你本机的数据，历史提交也不会因此被改写。`.gitignore` 只防止后续误加，不会自动取消已经跟踪的文件。

## 如果使用本地 Git

在已有仓库的 `dongming/develop` 分支上工作，先检查 `git status` 并处理自己的未提交更改，再按团队流程同步远端。把本包内容合并到仓库根目录，保留原 `.git` 和本机 `data`、`.venv`。随后：

```sh
git rm --cached --ignore-unmatch -- Group24_Smart_Pantry_GitHub/data/demo.db Group24_Smart_Pantry_GitHub/data/apple_health.json
git add .gitignore README.md UPLOAD_GUIDE.md Group24_Smart_Pantry_GitHub
git diff --cached --stat
git diff --cached --name-only
```

确认待提交没有数据库、健康数据、校准或密钥后，再提交和推送：

```sh
git commit -m "Add dual-load-cell USB inventory alerts and persistent calibration"
git push origin dongming/develop
```

不使用 force push；不要把旧目录重新 `git init` 后覆盖已有历史。

## 本次包含什么

- A/128 与 B/32 的 HX711 采样、双曲线和左右两点总重量校准。
- 校准文件的原子保存、校验与恢复；归零保留系数、按需完整重新校准。
- 真实 USB 重量绑定一个货道，稳定取放进入库存事件和 ntfy 队列。
- 启动、断线、重复帧、异常重量和事件重放处理。
- 更新后的界面、100 项 Python 测试、3 项网页状态测试及操作/进度文档。

用户已反馈克数大致可用、测试通知收到，并在启用库存联动后反馈流程可用。正式砝码精度、多个商品/位置的重复性、100 次实物动作与真实断网验收仍待记录，不在报告中冒充已完成。

## 本机继续使用

若原来已更新到库存联动版，可继续用原目录，本次主要整理文档和上传结构。不要删除原 `data/usb_calibration.json` 和数据库；它们保留校准、库存和绑定。

队友从 GitHub 新下载的源码没有这些数据，需建立自己的 `.venv`、设置 ntfy topic、为自己的机械装配校准并配置商品。代码见 `Group24_Smart_Pantry_GitHub/README.md`。

重新生成同样的源码上传包，在项目目录运行：

```sh
python3 tools/package_github.py
```

本包不含 CI 工作流；之前的测试结果来自实际执行的本地/云环境检查，不代表 GitHub Actions 已运行。
