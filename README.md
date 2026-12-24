# 森空岛 · 线下活动预约 TUI

森空岛（`com.hypergryph.skland`）线下活动预约接口（`zonai.hypergryph.com/api/v1/ticket/*`）的
终端工具：选城市 → 选活动 → 选日期 → 选场次 → 定延迟 → 定点开抢，带**余票监控**、**登录**（密码/验证码）。

> 仅供个人学习、自己账号预约用。请遵守森空岛用户协议与活动规则，不要多账号、不要高频轰接口。

## 文件

| 文件 | 说明 |
|---|---|
| `skland_ticket.py` | 核心库：签名 / API Client / 登录 / `candidate_dates()`，也可直接当 CLI 用 |
| `skland_tui.py` | 交互式 TUI（`noneprompt` + `loguru`，配色风格参考 BHYG_Legacy） |
| `skland_monitor.py` | 余票监控（单独跑，或从 TUI 菜单进） |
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
                （↑↓ 移动，空格多选多个时间段，回车确认；按时间顺序依次尝试）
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

手机号登录走的是鹰角账号：

1. `POST as.hypergryph.com/user/auth/v2/token_by_phone_code`
   `{"phone","code","appCode":"4ca99fa6b56cc2ba"}` → `data.token`
   （密码：`POST as.hypergryph.com/user/auth/v1/token_by_phone_password`）
2. `POST as.hypergryph.com/user/oauth2/v2/grant` `{token, appCode, type:0}` → `data.code`
3. `POST zonai.skland.com/api/v1/user/auth/generate_cred_by_code` `{kind:1, code}`
   → `data.cred` + `data.token`（签名 key）

结果写入 `skland_session.json`。

> 发验证码接口：`POST as.hypergryph.com/general/v1/send_phone_code` `{"phone","type":2}`
> 若返回 `status 102`「发送频率太高」等一会儿再试。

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

## 签名算法（逆向自 H5 `entry_index.js`）

```
msg  = path + (GET ? query : body) + timestamp
       + '{"platform":"3","timestamp":"<ts>","dId":"<did>","vName":"1.0.0"}'
sign = md5( hex( HMAC-SHA256(msg, key) ) )
key  = SK_TOKEN_CACHE_KEY（WebView localStorage 的 token）
```

请求头：`cred` / `timestamp` / `sign` / `did` / `vname: 1.0.0` / `platform: 3`
+ `origin: https://game.skland.com`、`x-requested-with: com.hypergryph.skland`。

主要接口（`https://zonai.hypergryph.com`）：

| 用途 | 请求 |
|---|---|
| 城市 | `GET /api/v1/ticket/cities` |
| 活动列表 | `GET /api/v1/ticket/activities?cityId=1&pageToken=&pageSize=10` |
| 活动详情 | `GET /api/v1/ticket/activity?activityId=…` |
| 场次/余量 | `GET /api/v1/ticket/sessions?activityId=…&date=YYYY-MM-DD` |
| 提交预约 | `POST /api/v1/ticket/order` `{"activityId":"…","sessions":[{"sessionId":"672","count":1}]}` |
| 订单详情 | `GET /api/v1/ticket/order?orderNo=…` |

## 常见问题

- **`10004` / `10003` 等 auth 错误** → token 过期，TUI 里重新登录（或重新进一次活动 H5 刷新）。
- **`102 发送频率太高`** → 发验证码被限流，等 1~2 分钟。
- **`10001 参数错误`（查场次）** → 日期格式要 `YYYY-MM-DD` 补零，请用日期列表选而不是手输。
- **`22004 账号已达报名人次上限`** → 这个账号在该活动已约满。
- 报错排查：看 `skland_tui.log`（TUI 的 DEBUG 日志）。

## 许可证

本项目采用 [GNU Affero General Public License v3.0](LICENSE)（AGPL-3.0-only）开源。

按 AGPL-3.0 要求，若你修改本项目并通过网络向用户提供交互服务，须向这些用户提供修改后版本的完整源代码；分发副本时亦须附带本许可证与相应源码。详见 `LICENSE` 全文。
