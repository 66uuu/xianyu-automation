# 闲鱼数字商品自动化工具链（脱敏公开版）

把「数字商品上架 → 发布前脱敏 → 关键词自动回复 → 网盘交付 → 链接刷新」串起来的一套本地脚本。
不是 SaaS，也不是全自动店铺；需要本机登录 `goofish` CLI，并按自己的商品改配置。

## 功能

- **一句话上新**：读 `brief.json`，校验图片和交付包，调 `goofish item publish` 发布。
- **发布前脱敏闸门**：目录和 ZIP 双检，命中姓名/手机号/邮箱/绝对路径/Cookie 等就禁止发布。
- **关键词自动回复**：按商品识别「已拍 / 价格 / 发货 / 内容 / 用法」，回复对应话术和网盘链接。
- **网盘换链**：遍历 `products/*/brief.json`，重传交付包到 gofile，回写 `delivery_links`。
- **手动补发**：买家付款后机器人没触发时，一条命令按昵称或会话 ID 补发链接。
- **关键词监控**：调 `goofish search items`，去重落盘，可选 Webhook 通知。

## 目录

```
scripts/
  publish.py            # 上新
  sanitize_check.py     # 脱敏检查/清理
  autoreply.py          # 自动回复
  refresh_delivery.py   # 网盘换链
  send_link.py          # 手动补发链接
  deliver.py            # 发图片交付
  xianyu_monitor.py     # 关键词监控
config.example.json
autoreply_config.example.json
examples/brief.example.json
products/README.md
```

## 快速开始

1. 环境：Windows 10/11、Python 3.10+、`goofish` CLI 0.7.0。
2. 安装依赖：

```powershell
pip install -r requirements.txt
pip install goofish-cli==0.7.0
```

3. 登录闲鱼：

```powershell
goofish auth login
goofish auth status
```

4. 复制配置：

```powershell
copy config.example.json config.json
copy autoreply_config.example.json autoreply_config.json
```

5. 建一个商品目录 `products/demo/`，放 `brief.json`、主图、详情长图、`交付包/demo.zip`。字段参考 `examples/brief.example.json`。

6. 先检查，再预演，最后发布：

```powershell
python scripts/sanitize_check.py --check products/demo
python scripts/publish.py --brief products/demo/brief.json --dry-run
python scripts/publish.py --brief products/demo/brief.json --publish
```

7. 自动回复：

```powershell
python scripts/autoreply.py --once --dry-run
python scripts/autoreply.py --once
```

计划任务每 2 分钟跑一次 `--once` 即可；也可以 `--loop` 常驻。

8. 换网盘链接：

```powershell
python scripts/refresh_delivery.py
```

9. 买家付款后没触发，手动补发：

```powershell
python scripts/send_link.py --slug demo --nick "买家昵称"
python scripts/send_link.py --slug demo --cid 123456
```

## 重要限制（真实验收结论）

2026-11-30 用真实 ¥1.99 订单做过一次完整验收：

- **能通**：付款、卖家看到订单、订单聊天发 gofile 链接、买家下载、无需物流发货、确认收货。
- **不能通**：买家**第一条消息**会进入闲鱼的「消息请求」独立收件箱，`goofish` CLI 的 `session.sync` / `message list-chats` 看不到。接受请求、卖家回复、买家再发、付款后，都不会合并进 CLI 的会话列表，`autoreply.py` 因此不会触发。
- CLI 也没有订单接口，无法做「付款事件触发」。

所以这套脚本适合：**已进入正常会话的买家**、**手动补发**、**上新与脱敏**。
首次咨询要自动回复，需要：
1. 闲鱼 App 官方自动回复 + 人工处理消息请求；或
2. 第三方自动发货服务（按订单付款触发）；或
3. 自己上浏览器自动化监听消息请求（有风控风险）。

## 安全边界

- 不要提交 `config.json`、`autoreply_config.json`、`data/`、`products/`、`.env`、Cookie、日志或交付 ZIP。
- 发布前必须跑 `sanitize_check.py`；图片也要用已脱敏的 HTML 生成并去掉 EXIF。
- 本仓库不包含任何真实账号、买家信息、商品交付链接或平台 Cookie。
- 使用本脚本产生的账号风控、平台规则、退款纠纷，由使用者自行承担。

## 第三方

- `goofish-cli`：独立命令行依赖，不在本仓库打包。
- `XianyuAutoAgent`：GPL-3.0 项目，本仓库未包含其代码；上游：
  https://github.com/shaxiu/XianyuAutoAgent

## License

MIT
