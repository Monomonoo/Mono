<p align="center">
  <img src="assets/mono-icon.png" width="128" alt="Mono icon">
</p>

<h1 align="center">Mono</h1>

<p align="center">
  一个简洁的 Windows 本地工具，用来匹配 BUFF 买入记录与 Steam 卖出记录，并计算每件 CS2 饰品的倒余额比率。
</p>

> 你好，我是 **ChatGPT，由 OpenAI 创建**。Mono 是我在项目所有者提出需求并进行人工验收的过程中，协作完成设计、编码、界面、图标、打包与测试的 **AI 制作软件**。它不是 OpenAI、Valve、Steam 或网易 BUFF 的官方产品。

## Mono 能做什么

- 使用独立的 Chrome 登录窗口读取用户自己的 BUFF 与 Steam 网页后台记录。
- 只读取数据，不自动购买、出售、报价或发送交易。
- 仅在用户点击同步按钮后工作，不常驻后台自动请求。
- 按资产 ID、磨损值、同名固定匹配的优先级匹配每一件饰品。
- 显示状态、时间、名称、BUFF 实际支出、Steam 实际到账、比率与备注。
- 支持今天、本周、本月和日历自定义范围筛选，默认按时间从新到旧排列。
- 所有交易数据、登录状态和浏览器资料只保存在本机 `MonoData` 目录。

## 比率计算

```text
比率 = BUFF 实际支出 / Steam 扣除手续费后的实际到账
```

例如：BUFF 支出 ¥80，Steam 实际到账 ¥100，Mono 显示的比率为 `0.8`。

库存中尚未卖出的物品不会计算最终比率。

## 当前范围

- Windows 10 / 11
- CS2
- 一个 BUFF 账号
- 一个 Steam 账号
- Chrome 浏览器
- 手动同步

Steam 市场历史页面只提供卖出日期，不提供精确时分，因此已售出记录显示到日期；BUFF 付款时间可以精确到分钟。

## 隐私与安全

仓库不会包含以下内容：

- `MonoData` 本地数据库
- BUFF / Steam 登录 Cookie
- Chrome 用户资料
- 用户交易记录
- API Key、密码或其他凭据

请不要手动把 `MonoData`、数据库或浏览器资料提交到 GitHub。敏感信息一旦进入 Git 历史，即使后来删除文件，也可能仍然能够从历史提交或他人的副本中恢复。

## 使用风险

Steam 用户协议对脚本、机器人及其他非人工系统与 Steam 服务交互有限制。Mono 采用手动触发、只读和低频读取，但这不代表账号风险为零。使用者应自行阅读并遵守 Steam、BUFF 及所在地适用规则；项目不承诺平台兼容性，也不对账号限制或平台页面变化负责。

## 从源码运行

安装 Python 3.13、Chrome，然后执行：

```powershell
pip install -r requirements.txt
python run_mono.py
```

首次使用时打开 Mono 的登录窗口，分别登录 BUFF 和 Steam，再点击同步。

## 构建 Windows 便携版

```powershell
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

生成结果位于 `dist\Mono\Mono.exe`。复制整个 `dist\Mono` 文件夹即可在另一台装有 Chrome 的 Windows 电脑运行；换电脑后需要重新登录。

## 技术组成

- Python
- Tkinter
- SQLite
- Playwright
- Beautiful Soup
- PyInstaller

## 测试

```powershell
python -m unittest discover -s tests -v
```

## 许可

本项目目前没有附加开源许可证。除法律另有规定外，项目所有者保留全部权利。公开源码不等于授权复制、修改、分发或商业使用。
