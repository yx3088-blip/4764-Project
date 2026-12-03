# API

所有写请求：`Content-Type: application/json`，设置了 `PANTRY_TOKEN` 时使用 `Authorization: Bearer <token>`。前端与 API 同源。返回 JSON；400 输入问题，401 token，403 origin，409 顺序/状态冲突，502/503 标签服务问题。

| Method | Path | 内容 |
|---|---|---|
| GET | `/api/health` | 服务可达，无凭据 |
| GET | `/api/state?day=2026-11-29` | 库存、待确认/近期事件、指定日营养、提醒 |
| GET | `/api/device-config` | 已配置通道、revision、baseline、unit_g |
| GET | `/api/export` | 完整记录 JSON，不含密钥和照片 |
| GET | `/api/usb-live` | 可选 USB 实时状态、signed 原始计数、零点及最近 300 个样本；`unit: "counts"`，不是克 |
| POST | `/api/usb-live/zero` | `{}`；以最近 10 个新鲜样本重设内存零点，未就绪返回 409；不写库存 |
| POST | `/api/lanes/1` | `{product: {...}, count: 4}`，递增 revision |
| POST | `/api/events` | 单个设备事件 |
| POST | `/api/events/{id}/resolve` | consume / return / refill / review / dismiss |
| POST | `/api/labels/extract` | `{mime_type, image_base64}`，返回待复核 draft |
| POST | `/api/settings` | `{caffeine_cutoff: "15:00", low_stock: 1}` |
| POST | `/api/simulate` | demo 专用：remove/add/noise + lane_id，offline/reconnect |

USB 诊断需启动参数 `--usb-port`，省略时返回 `enabled: false`。状态包括 connecting / zeroing / live / stale / error / stopped。超过 3 秒无有效新读数进入 stale；首帧等待超过 20 秒进入 error。前端只在 live 状态显示当前变化量。开始自动取零点，零点与历史仅在本次服务运行期间保留。详见 [Mac USB 指南](USB_LIVE.md)。

设备事件示例：

```json
{"event_id":"rack24:1","device_id":"rack24","sequence":1,"lane_id":1,"revision":1,"before_g":1000,"after_g":750,"captured_at":"2026-11-30T01:00:00Z","source":"sensor"}
```

`after_g-before_g` 是有符号变化量。第一次序号必须为 1，之后逐条连续；同 ID、同内容重发安全，改内容复用 ID 返回 409。before weight 必须匹配服务端基线。只有收到 `ok: true` 且 event_id 一致才确认并移除队列头部。

取出产生 `pending removal`；增加产生 `pending addition`。不符合整数件数的重量变化产生 `review`。处理方式：

```json
{"action":"consume","units":1}
{"action":"return","removal_id":"rack24:1"}
{"action":"refill"}
{"action":"review","units":1}
{"action":"dismiss"}
```

consume 可传带时区的 `consumed_at`；网页默认使用确认时刻。统计按 America/New_York 日期。review 只确认移动件数，不改变真实重量；若绝对重量依然不符，检查后重设基线。dismiss 只关闭待确认项，不撤销库存。消费记录保存当时商品营养快照，后续修改商品不改写历史。

原型只有一个 rack；不要让多个独立设备同时控制同一通道。设备时钟须先校时。数据库与设备状态需一起备份、一起规划恢复。
