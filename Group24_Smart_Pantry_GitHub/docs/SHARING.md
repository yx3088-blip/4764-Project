# 上传 GitHub 与交接

交付文件夹 `Group24_Smart_Pantry_GitHub` 的这一层就是仓库根目录。打开它应直接看到 `README.md`、`run.py`、`firmware/` 和 `docs/`。

使用本次 **完整** `Group24_Smart_Pantry_GitHub.zip`，不要用 `Group24_USB_Live_Update.zip` 建新仓库；后者仅是旧项目的增量更新。Mac 与 Windows 不需要分别建仓库。

## 用 GitHub 网页上传

1. 在自己的 GitHub 账号下新建仓库，例如 `smart-pantry-rack`。组内协作可选择 Private。
2. 解压 ZIP，打开里面的 `Group24_Smart_Pantry_GitHub` 文件夹。
3. 在 GitHub 仓库页面选择 **Add file → Upload files**；空仓库可使用上传现有文件的入口。
4. 将这一层里面的文件和子文件夹一起拖进去。确认根目录能直接看到 `README.md` 和 `run.py`。不要只上传 ZIP，也不要把其他项目和临时文件一起拖进去。
5. 同时包含 `.gitignore`、`.gitattributes`、`.env.example` 和 `.github/`。Mac Finder 按 **Command+Shift+.** 显示点号文件；Windows 文件资源管理器启用“显示隐藏的项目”后检查。
6. 写一个提交说明，如 `Add Smart Pantry code and assembly guide`，按页面按钮完成提交。
7. 如果是 Private 仓库，在仓库设置中邀请两位队友；给他们仓库链接，优先让他们读 README 和逐步组装手册。

网页上传方式依据 [GitHub 官方说明](https://docs.github.com/en/repositories/working-with-files/managing-files/adding-a-file-to-a-repository)。

## 已使用 Git 的同学

先在 GitHub 建好空仓库，再在本文件夹运行下面的命令。将 URL 替换成自己的仓库；不要把占位地址原样执行。

```sh
git init
git add .
git status
git commit -m "Add Smart Pantry code and assembly guide"
git branch -M main
git remote add origin https://github.com/YOUR_ACCOUNT/smart-pantry-rack.git
git push -u origin main
```

这组命令用于新空仓库。已有仓库请先 clone，在分支上合并文件，不使用 force push 覆盖原有提交。

## 上传后的检查

- 根目录直接显示 README 和 `run.py`，README 的图片/说明链接能打开。
- 队友按 [Mac](SETUP_MAC.md) 或 [Windows](SETUP_WINDOWS.md) 在自己的机器创建 `.venv`，不要传递整个虚拟环境。
- 仓库启用 Actions 时，`.github/workflows/tests.yml` 会在 macOS 与 Windows 上运行 Python、网页状态及语法检查。检查实际结果后再称平台测试通过。它不连接实物或调用 Gemini，也不是网站部署。
- GitHub Pages 不能单独运行这个项目的 Python API/SQLite。网站运行按 [平台说明](INDEX.md) 或 [部署说明](DEPLOYMENT.md)。

工作流采用官方 [checkout](https://github.com/actions/checkout)、[setup-python](https://github.com/actions/setup-python) 和 [setup-node](https://github.com/actions/setup-node)。

## 后续一起改

- 改之前先 pull；固件、接线表和网页字段的变化写在同一次提交说明中。
- 修改 GPIO 时同步更新 `config.example.json`、`HARDWARE.md` 和逐步组装手册。
- 新增 CAD/STL 时放到 `mechanical/`，注明版本、实测尺寸和装配情况。
- 使用完整最新代码；不要只复制一个 `main.py` 给队友，它依赖同目录的多个模块。
- `.gitignore` 已排除运行数据库、日志、真实设备配置、校准、队列和虚拟环境；`data/` 只保留共享的 `README.md` 目录说明。网页上传不会替你过滤整个本地文件夹，后续上传仍应选择实际需要的文件。
- 分享的是源代码与空白模板。实际测试结果填完并核实后再单独提交，保留原始记录。

## 重新生成交付 ZIP

在仓库根目录运行 `python tools/package_source.py --github`（Mac 用 `python3`）。输出在仓库旁边的 `output/Group24_Smart_Pantry_GitHub.zip`，保留共享代码、说明和 reports，排除本地运行数据、真实配置、虚拟环境、缓存与旧 ZIP。打包程序不替代 GitHub 提交前的文件核对。
