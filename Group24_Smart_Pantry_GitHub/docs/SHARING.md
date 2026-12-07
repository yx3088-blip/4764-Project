# 上传 GitHub 与交接

现有仓库为 [yx3088-blip/4764-Project](https://github.com/yx3088-blip/4764-Project)，本次工作基于 `dongming/develop`。**仓库根目录包含 `Group24_Smart_Pantry_GitHub/` 子文件夹，`run.py` 在子文件夹内。** 不要改变这一层级。

完整步骤见仓库根目录的 [UPLOAD_GUIDE.md](../../UPLOAD_GUIDE.md)。使用 `SmartPantry_GitHub_Upload.zip`，解压后将根目录 README、UPLOAD_GUIDE、隐藏的 .gitignore 和项目文件夹一起上传至该分支根目录。网页上传不会自动过滤私有文件，也不会删除分支中已有的旧数据库。

- 保留本机的 `data`、`.venv` 和设备配置；分享源码，不分享运行数据。
- 分支原来已跟踪 `data/demo.db` 和 `data/apple_health.json`，按上传指南取消跟踪或在 GitHub 删除当前分支文件；本机保留。
- `.gitignore` 已覆盖数据库、健康数据目录、校准、密钥、离线状态、缓存和输出包。只保留 `data/README.md` 与 `firmware/config.example.json` 等空白模板。
- Mac Finder 用 Command+Shift+. 显示隐藏文件。仓库没有实际的 `.github/` 测试工作流，不把历史文档中的 CI 计划当成已经运行。
- GitHub Pages 不能单独运行 Python API / SQLite；运行网页按 [USB 实物操作](USB_INVENTORY.md) 或 [Mac 安装](SETUP_MAC.md)。

在含 `run.py` 的项目目录生成仓库结构上传包：

```sh
python3 tools/package_github.py
```

输出到仓库根目录 `output/SmartPantry_GitHub_Upload.zip`。原 `tools/package_source.py --github` 仍可生成仅含项目文件夹的运行源码包；上传现有 GitHub 仓库优先使用新打包脚本。
