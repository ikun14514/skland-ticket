# 森空岛 · 线下活动预约 TUI

**如果你是购买得到的此软件说明你被骗了，尽快联系退款**

**不得在国内社群明示本项目，包括但不限于截图，链接等。**

**我们的服务是尽最大限度提供的，若您因使用本程序造成的一切经济、法律后果由您个人承担。**

**使用本项目以任何形式牟利后果自负。**

森空岛（`com.hypergryph.skland`）线下活动预约接口（`zonai.hypergryph.com/api/v1/ticket/*`）的
终端工具：选城市 → 选活动 → 选日期 → 选场次 → 定延迟 → 定点开抢，带**余票监控**、**登录**（密码/验证码）。

> 仅供个人学习、自己账号预约用。请遵守森空岛用户协议与活动规则，不要多账号、不要高频轰接口。
> 若版权方（或相关公司实体）想要下线本项目，请通过 Issue 或 邮件 depthscaper@gmail.com 联系我，我会第一时间下线本项目并配合消除影响。

## 文件

| 文件 | 说明 |
|---|---|
| `skland_ticket.py` | 核心库：签名 / API Client / 登录 / `candidate_dates()`，也可直接当 CLI 用 |
| `skland_tui.py` | 交互式 TUI（`noneprompt` + `loguru`，配色风格参考 BHYG_Legacy） |
| `skland_monitor.py` | 余票监控（单独跑，或从 TUI 菜单进） |
| `skland_notify.py` | Server酱 Max 推送（预约成功 / 有票提醒） |
| `skland_session.json` | 登录态：`cred` / `token` / `did` / `hg_token`（**含凭证，别外传**） |
| `skland_tui_last.json` | 上一次抢购的选择（活动/日期/场次/延迟…） |
| `skland_order_result.json` | 预约成功时的原始返回（含 orderNo） |
| `skland_tui.log` | TUI 文件日志（DEBUG，出错看这个） |
| `requirements.txt` | `noneprompt`、`loguru` |

## 安装

```bash
pip install -r requirements.txt      # noneprompt + loguru（非交互/无提示用）
```

## 使用

### 1) TUI（推荐）

```bash
python3 skland_tui.py
```

主菜单：

```
? 请选择操作
❯ 开始预约
  余票监控
  NTP 校时
  登录 / 切换账号
  退出
```

**开始预约** 的流程：

```
请选择城市      上海 / 北京 / 成都   （来自 /api/v1/ticket/cities）
请选择活动      活动名 + 状态 + 展示期
  状态: ONGOING | 开约: 12-24 12:00:00 | 余量: 0 | precheck: {...}
请选择日期      优先 availableDates；为空时从活动详情解析
                （firstSessionStartAtTs ~ lastSessionStartAtTs 的区间）
                选项带统计：2026-12-25 周五 · 11 场 · 可约 0 · 余 0
请选择场次      场次 640 | 10:00-11:00 | 余 50 | 可约
                （↑↓ 移动，空格多选多个时间段，回车确认）
是否自定义尝试优先级？
  ❯ 按时间顺序（默认）
    自定义优先级（逐个选择顺序）
  选「自定义」后会依次询问第 1 / 2 / … 优先级场次，每轮从剩余场次中单选；
  尝试顺序即你选出的顺序，抢购时按此顺序依次下单、失败后切下一个
下单请求延迟    秒，默认 0.35（每次 POST 之间的间隔，带随机抖动）
最长抢购时长    秒，默认 300
每场预约人数    默认 1
开始方式        自动：等到 reserveStartAtTs 开抢 / 立即开始 / 手动指定时间
确认开始抢购？  (Y/n)
```

抢购循环（`skland_ticket.Client.create_order`）：

- `code 0` → 成功，打印 `orderNo`
- `22001` 拥挤 → 重试；`22002` 未开始 → 重试
- `22003` 售罄 → 自动切换下一个时间段；同一时间段连续异常 5 次（非拥挤/未开始）也切换；一轮全部试完后会重头再试直到超时
- `22004` 账号上限 / `22009` 不可预约 / `14010` 封禁 → 停止
- 其它错误（如 token 过期 `10004`）→ 打印后继续

### 2) 登录

主菜单 →「登录 / 切换账号」：

```
? 登录方式
❯ 手机号 + 密码
  手机号 + 验证码
  Token 登录
? 手机号   (11 位校验)
   密码 → 隐藏输入 / 验证码 → 先发短信再输 6 位码
→ 登录成功  cred=… token=…
```

**Token 登录**（免手机号验证，粘贴内容会自动识别格式）：

- 鹰角通行证 token（`as.hypergryph.com` 登录返回的 `data.token`）→ 自动走 OAuth 换取 `cred` + 签名 `token` + `did`
- 森空岛会话凭证 `cred` / `token` / `did`（从 App 或 H5 抓包/localStorage 获得）→ 直接写入 `skland_session.json`，支持 JSON、键值对或按空格/逗号分隔，例如：
  ```
  {"cred":"...","token":"...","did":"..."}
  cred=... token=... did=...
  ```
  省略 `did` 时沿用现有会话里的 `did`；输入为隐藏回显，成功后只打印前 8 位。

**本地保存 token，免验证码复用**：

- 无论手机号登录还是 Token 登录，成功后都会把鹰角通行证 token 一并存进 `skland_session.json` 的 `hg_token` 字段（仍在 `.gitignore` 中，不会上传）。
- 下次进入「Token 登录」会优先询问是否**使用本地已保存的鹰角 token**，确认后自动刷新 `cred` / `token` / `did`，无需再收短信验证码。
- 如果 `cred` / `token` 缺失但本地有 `hg_token`，启动「开始预约」时也会自动用它恢复会话。

> 注意区分：`hg_token` 是**鹰角通行证 token**（手机号登录时由 `as.hypergryph.com` 返回），与 `skland_session.json` 里的 `cred` / `token`（森空岛会话凭证）不是同一个东西。单独粘贴 `cred`（32 位字母数字）无法换取会话，需要完整提供 `cred` / `token` / `did`，或走手机号登录。

### 3) 余票监控

**命令行**：

```bash
python3 skland_monitor.py --activity tkc154f5d8a1b3070c
python3 skland_monitor.py --activity ... --interval 20     # 20s 一次
python3 skland_monitor.py --activity ... --once            # 只看一次
python3 skland_monitor.py --activity ... --auto-book       # 有余票直接下单
python3 skland_monitor.py --city 1                         # 不指定活动，用该城市的活动
```

输出示例：

```
[05:01:14] 上海·《明日方舟》玲珑心愿主题快闪活动 第1阶段 | ONGOING | remainStock=0 | soldOut=True | accountLimit=True
    2026-12-25: 11 场 · 可约 0 · 余 0
    2026-12-26: 11 场 · 可约 0 · 余 0
    2026-12-27: 11 场 · 可约 0 · 余 0
```

一旦有 `selectable && remain>0` 的场次 → 响铃（`\a`）+ `★★★ 有票了！` + 列出场次；
`--auto-book` 会立刻对该场次调 `POST /api/v1/ticket/order`。

**TUI 里**：主菜单选「余票监控」→ 选城市 → 选活动 → 输入监控间隔 → 开始轮询（Ctrl‑C 停）。

### 4) 命令行（不走 TUI）

```bash
python3 skland_ticket.py --list                              # 看活动列表
python3 skland_ticket.py --activity <id> --info              # 活动详情
python3 skland_ticket.py --activity <id> --at auto --date auto --sessions auto
```

## NTP 校时

抢购对时间很敏感，内置 SNTP（UDP 123）校时：

- 库函数：`skland_ticket.ntp_sync()` → `(host, offset, rtt)`，`offset = NTP时间 - 本地时间`
  （用 `getaddrinfo(AF_INET)` 解析 + 收发中点抵消 RTT；依次试 `ntp.aliyun.com`、`ntp1.aliyun.com`、`cn.pool.ntp.org`、`ntp.tuna.tsinghua.edu.cn`、`time.cloudflare.com`）
- CLI：`python3 skland_ticket.py --activity <id> --info --ntp` 会给 `c.offset` 用 NTP 值
- TUI：主菜单「**NTP 校时**」可随时查本地时钟偏差；`run_race()` 开始前会自动做一次 NTP 校时
  （失败就退回活动详情 `serverTimeMs` 的偏移，且该校时已改成用请求收发中点抵消 RTT）
- 代码里用 `c.offset`：`当前服务器时间 = time.time() + c.offset`

## 从源码构建

### Linux 单文件可执行

```bash
pip install -r requirements.txt pyinstaller
pyinstaller --onefile --name skland_tui --clean --noconfirm skland_tui.py
# 产物: dist/skland_tui
```

### Windows `skland_tui.exe`

**方式 A：在 Windows 上直接打**（最简单）

```bat
pip install -r requirements.txt pyinstaller
pyinstaller --onefile --name skland_tui --clean --noconfirm skland_tui.py
:: 产物: dist\skland_tui.exe
```

**方式 B：在 Linux 上用 wine 交叉构建**（我们在 Ubuntu 22.04 上走通的）

```bash
# 1) 装 wine64
apt-get install -y --no-install-recommends wine64        # 可执行文件是 wine64-stable
# 2) 下载 Windows 版 Python（embeddable zip）
curl -L -o py.zip https://mirrors.huaweicloud.com/python/3.11.9/python-3.11.9-embed-amd64.zip
unzip py.zip -d ~/winpy
sed -i 's/^#import site/import site/' ~/winpy/python311._pth
# 3) 装 pip + 依赖（get-pip.py 可从 mirrors.aliyun.com/pypi/get-pip.py 拿）
cd ~/winpy
curl -L -o get-pip.py https://mirrors.aliyun.com/pypi/get-pip.py
wine64-stable python.exe get-pip.py -i https://pypi.tuna.tsinghua.edu.cn/simple
wine64-stable python.exe -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple pyinstaller noneprompt loguru
# 4) 复制源码、构建
cp /root/skland_ticket/{skland_ticket.py,skland_tui.py} .
wine64-stable python.exe -m PyInstaller --onefile --name skland_tui --clean --noconfirm skland_tui.py
# 产物: ~/winpy/dist/skland_tui.exe  (PE32+)
```

> ⚠️ wine 下直接 `wine64-stable python.exe …` 会报
> `Fatal Python error: init_sys_streams: can't initialize sys standard streams / [WinError 6] Invalid handle`
> —— 因为 stdio 是管道。**用 `script` 给它一个 pty 就行**：
> ```bash
> script -qec 'wine64-stable python.exe -m PyInstaller --onefile --name skland_tui skland_tui.py' /dev/null
> ```

**运行**：把 `skland_session.json`（或登录后生成的）放到 exe 同目录，
```bat
skland_tui.exe
```
（程序用“自身所在目录”找 `skland_session.json` / 日志，打包后会取 `sys.executable` 的目录）

## 常见问题

- **`10004` / `10003` 等 auth 错误** → token 过期，TUI 里重新登录（或重新进一次活动 H5 刷新）。
- **`102 发送频率太高`** → 发验证码被限流，等 1~2 分钟。
- **`10001 参数错误`（查场次）** → 日期格式要 `YYYY-MM-DD` 补零，请用日期列表选而不是手输。
- **`22004 账号已达报名人次上限`** → 这个账号在该活动已约满。
- 报错排查：看 `skland_tui.log`（TUI 的 DEBUG 日志）。

## CI 与发版

- `.github/workflows/build.yml`：push 到 `main` 或手动触发时，构建 Windows / Linux 的 `skland_tui` 与 `skland_monitor` 产物。
- `.github/workflows/release.yml`：以下两种方式触发，自动打 tag、生成 Release Notes 并附带两个平台的可执行文件：
  - **自动**：push 到 `main` 的提交中包含 Conventional Commit 格式的 `feat` / `fix`（含 `feat(scope):`、`fix!:` 等）
  - **手动**：Actions → `release` → Run workflow，可选 `bump`（`auto` / `patch` / `minor` / `major`）或直接指定 `tag`（如 `v1.2.0`）
- 版本按最新 `v*` tag 递增：`feat` → minor，`fix` → patch，破坏性提交（`!:`）→ major；`auto` 按上次 tag 以来的所有提交判断。

## 致谢

交互风格与 TUI 控件选型参考了 [ZianTT/BHYG_Legacy](https://github.com/ZianTT/BHYG_Legacy)
（AGPL-3.0，Copyright © 2023-2024 ZianTT, FriendshipEnder）。

## 许可证

Copyright (C) 2026 depthscaper

本项目采用 [GNU Affero General Public License v3.0](LICENSE)（AGPL-3.0-only）开源。

按 AGPL-3.0 要求，若你修改本项目并通过网络向用户提供交互服务，须向这些用户提供修改后版本的完整源代码；分发副本时亦须附带本许可证与相应源码。详见 `LICENSE` 全文。
