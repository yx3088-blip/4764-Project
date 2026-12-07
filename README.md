# Smart Pantry Rack · Group 24

EECSE4764 · Fall 2026。项目代码保留在 [`Group24_Smart_Pantry_GitHub/`](Group24_Smart_Pantry_GitHub/) 子目录。

当前实现：同一托盘的两根 load cell 接一块 HX711 的 A/B 通道，经 USB 在网页显示重量；校准自动保存，重启恢复；选择商品货道并启用联动后，稳定取放更新库存，经 ntfy 发送手机通知。

- [项目说明与启动](Group24_Smart_Pantry_GitHub/README.md)
- [真实 USB 库存、持久校准与手机通知操作](Group24_Smart_Pantry_GitHub/docs/USB_INVENTORY.md)
- [当前进度与待验收项](Group24_Smart_Pantry_GitHub/PROJECT_STATUS.md)
- [测试记录](Group24_Smart_Pantry_GitHub/docs/TEST_RESULTS.md)
- [本次 GitHub 上传说明](UPLOAD_GUIDE.md)

仅查看 demo 网页：

```sh
cd Group24_Smart_Pantry_GitHub
python3 run.py --mode demo
```

浏览器打开 http://127.0.0.1:8764 。真实称重、校准、商品配置和通知设置按操作指南完成。两根传感器合计对应一个商品货道。

2026-12-07 用户已反馈基础实物流程可用；软件验证为 100 项 Python 测试、3 项网页状态测试及合成数据浏览器流程。没有正式称重误差、实物动作准确率或完整三路验收结论。

数据库、健康导出、校准、密钥、设备状态和虚拟环境留在各自电脑，不随源码共享。GitHub 托管代码，不会自动启动 Python 网页服务。
