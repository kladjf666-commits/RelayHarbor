# RelayHarbor · macOS 开发交接

**给在 Mac 上接手的开发者或 Agent。先把现有功能在 macOS 上跑通，再推进专用浏览器。** 用户希望 Google、Claude 所在的浏览器稳定使用住宅出口，日常浏览器和其他软件照常分流。Clash 必须保持「规则」模式，用户自己选前置节点。

先读 [README 的开关组合](README.md#开关组合)、[设计架构](README.md#设计架构) 和 [浏览器隔离评审](docs/browser-isolation.md)。README 描述现有功能。评审中的独立资料目录、专用快捷方式和系统级网络限制属于改进建议，尚未实现。

## 先确认工作区与权限

1. 读取 Mac 上适用的 `AGENTS.md` 和用户级 `task-rules`。先检查工作目录、分支、最近提交、未提交改动和未跟踪文件。保留用户已有工作，不要用重置或覆盖整个目录的方式同步。
2. 本次交接时 Windows 的 HEAD 为 `9f58aef`，**工作区内容超出该提交**。当时 `browser_proxy.py`、`firefox_prefs.py`、`tests/test_browser.py`、`tests/loopback.py`、`assets/RelayHarbor.icns`、`docs/browser-isolation.md` 和本文件都未被 Git 跟踪，另有多处已修改文件。Mac 即使处于相同提交，也要核对下面的文件和功能标记。不要只复制 `main.m`。
3. 本次交接覆盖源码开发、隔离测试和构建。Windows 上的安装与浏览器测试授权不自动延伸到 Mac。**禁止真实或模拟切换节点、增加代理组、改订阅、改内核或重载用户的 Clash。** 未获 Mac 端明确授权前，不运行 `install.sh`、不启动真实后台、不写 LaunchAgent、不改系统代理、TUN 或防火墙，不改用户浏览器配置或结束浏览器进程。
4. **所有下载由用户亲自完成。** 先检查本机工具和缓存。不要触发自动安装、包管理器拉取、工具链下载或内核资源更新。若缺资源，提供官方链接、所需文件名、版本和建议路径，继续不依赖它的任务。若缺项目文件，先检查本地分支和已有副本，再列出需要用户同步的文件。不要同步运行目录、账号、订阅、浏览器资料或备份。
5. 优先等待进程退出或一次阻塞等待。能靠结束通知解决就不设定时任务。确需长任务监控时，全会话合并为一个任务，首次及后续间隔均至少 5 分钟，记录进程、日志和成功条件，结束即停。禁止短间隔轮询或重复打印日志。若另行授权委派，把下载、监控和节点限制原样传递。

先在仓库根目录运行以下只读检查。

```bash
git status --short --branch --untracked-files=all
git log -1 --oneline
git ls-files --stage build.sh install.sh
for file in README.md docs/browser-isolation.md main.m build.sh install.sh \
  assets/RelayHarbor.icns Script.js control.py gateway.py browser_proxy.py \
  firefox_prefs.py tests/test_browser.py tests/test_routes.py tests/loopback.py \
  tests/rules.js windows/MainForm.cs
do
  test -s "$file" || printf '缺少或为空   %s\n' "$file"
done
grep -nE 'browser_only|new_listener|browser-route.json' control.py
grep -nE 'specialProxy|inboundName|inboundPort' browser_proxy.py
grep -nE 'browser_only|接入 Chrome|strict-clash' main.m
grep -nE 'check_independent|check_toggle' tests/loopback.py
```

## 当前进度与验收基线

| 范围 | 交接时已有证据 | Mac 要补的证据 |
| --- | --- | --- |
| 共享路由与后台 | Windows 上 23 个 Python 单测、脚本检查和固定节点回环测试通过 | 使用 Mac 自带的实际运行解释器和本地 Mihomo 重跑，尤其验证专用入口元数据 |
| 浏览器出口 | Windows 的 Edge 在助手全局模式下测过公网出口。规则与独立保护组合已在隔离内核验证 | 尚无真实 Mac 浏览器公网测试。不得将 Windows 的结果当作 Mac 验收 |
| macOS 客户端 | `main.m` 已有两组开关、Chrome / Firefox 启动及 `browser_only` 状态 | 本机编译、签名、窗口布局、套接字、启动参数、配置恢复和后台部署仍待验证 |
| 专用浏览器 | 已完成[风险分析与验收建议](docs/browser-isolation.md#实施顺序与验收) | 先确认产品选择，再实现独立资料和实例生命周期 |

**最重要的回归用例**是顶部选「遵循 Clash 规则」，下方开启独立保护。普通应用应保留订阅中原本的直连和拦截，受保护浏览器则统一走住宅出口。只给浏览器用住宅时，顶部可以关闭。两种情形都依赖 Clash 在线。

| 顶部状态 | 下方关闭，浏览器已接入 | 下方开启，浏览器已接入 | 其他由 Clash 接管的应用 |
| --- | --- | --- | --- |
| 关闭 | 订阅原规则 | 仅住宅，顶部显示关闭，控制器返回 `browser_only` | 订阅原规则 |
| 遵循 Clash 规则 | 同其他应用 | 仅住宅 | 保留直连和拒绝，代理请求经住宅 |
| 全局代理 | 跟随顶部全局规则 | 仅住宅，额外核验连接 | 被接管的 TCP 统一经住宅 |

下方开关在已接入的同一窗口支持「开 → 关 → 开」，旧连接中断，刷新即可。关闭后浏览器仍依赖助手和 Clash，并可能按规则直连。开启后如果无法核验，必须阻断，禁止回退普通代理或直连。住宅服务商可能拒绝本地来源，不能去掉前置。独立保护会跳过订阅的 `DIRECT` 和 `REJECT`，这是现版预期。

## 第一阶段　对齐 Mac 客户端和共享后台

按下列顺序排查。共享模块的改动会影响 Windows，尽量将平台差异留在对应适配位置。

| 文件 | 首先核对什么 |
| --- | --- |
| [main.m](main.m) | `render`、`sync:`、`updateBrowserStatus`、`policyChanged:`、`startBrowser:`。顶部关闭但收到 `browser_only` 是成功。检查中文长组名、保存失败、后台暂不可用以及连续点击时状态是否准确。Mac 当前支持 Chrome、Firefox |
| [control.py](control.py) | `Local.connect` 查找同用户 Unix 套接字。`wrap`、`global_front`、`new_listener`、`apply_action` 构造规则和带认证的随机回环入口。只使用现有组或节点作为 `dialer-proxy`，不要改原节点、测速、GLOBAL 成员或写死订阅名 |
| [gateway.py](gateway.py) | 安装为 `switch.py`，以 `python3 -I` 运行。`serve` 监听的浏览器入口为 `127.0.0.1:18758`。`watch_mode` 清理不符合当前开关的连接，`guard_route` 检查当前路径，`watch_subscription` 跟踪订阅和独立开关变化 |
| [browser_proxy.py](browser_proxy.py) | `route` 检查内核模式和住宅出站，`tunnel` 建立 CONNECT，`verified` 核对源端口、目标、`inboundName`、`inboundPort`、`specialProxy` 和 `chains`。核验前不得转交浏览器 TLS 握手、Cookie 或 HTTP 内容 |
| [firefox_prefs.py](firefox_prefs.py) | 只用临时 Firefox 配置，验证重复接入不重复写块、关闭可恢复、用户其他偏好保留、标记损坏时停止写入 |
| [Script.js](Script.js) | 原样返回订阅。分流由共享控制器在内存中完成。不要把路由逻辑再搬进全局脚本 |
| [build.sh](build.sh) 与 [install.sh](install.sh) | 界面从应用包读取 `control.py`，后台从运行目录读取另一份。核对两份内容、解释器、脚本名、文件权限、图标、签名与启动路径 |

### 需要重点验证的 Mac 差异

- **本机控制接口**　首选 `/var/run/clash-verge-service/users/<uid>/verge-mihomo.sock`，备用为 Python `tempfile.gettempdir()` 下的 `verge-mihomo.sock`。验证文件类型和所有者，路径不匹配时保留拒绝行为。回环测试替换了控制接口，不能覆盖真实 Unix 套接字发现。建议用临时 Unix 套接字补测试。
- **路径与启动**　助手目录为 `~/Library/Application Support/Firefox Oregon Relay/browser-switch/`，Verge 目录为 `~/Library/Application Support/io.github.clash-verge-rev.clash-verge-rev/`。LaunchAgent 标签为 `local.oregon.browser-switch`。界面和后台实际使用 `/usr/bin/python3`，不能仅凭终端中的另一个 Python 通过测试就判定可运行。
- **配置与凭据**　`residential-mode`、`browser-mode` 表示用户意图，`browser-route.json` 含入口认证，`residential.json` 含明文住宅凭据。核对原子更新、权限及订阅重建后的失效处理。不要打印文件内容、完整连接列表、代理口令、用户 IP 或浏览器个人资料。
- **两个端口**　浏览器只接入固定的 `18758`。后台开启保护时使用内核专用入口，随机端口不应与常规端口冲突。没有专用入口记录时，只有严格匹配全局住宅规则的配置才允许经混合端口核验。普通规则下禁止借用混合端口放行受保护请求。
- **浏览器进程**　现版 Chrome 使用启动参数，不指定独立资料目录。完全退出后须通过助手重新接入。检查 `NSWorkspaceOpenConfiguration.arguments` 是否实际进入新进程。同一窗口切换独立开关不应要求重启。Firefox 使用 `-profile` 和持久的 `user.js` 设置。普通浏览器正在运行时，不要擅自终止它。
- **状态准确性**　当前界面主要根据开关和内核状态显示提示。检查端口已被占用、后台启动失败、普通浏览器未接入等情形。没有连接证据时不要声称当前窗口受保护。

## 第二阶段　离线验证和构建

先检查本机已有的 Command Line Tools、Cocoa SDK、Python 3.9 及以上、Node.js 和 Mihomo。确认不会触发安装或下载再运行对应步骤。下列命令均从仓库根目录开始。任一步失败，记录失败项并继续独立检查。

```bash
bash -n build.sh && bash -n install.sh
git diff --check
/usr/bin/python3 -B -c 'import sys; print(sys.version); assert sys.version_info >= (3, 9)'
/usr/bin/python3 -B -m unittest discover -s tests
node tests/rules.js
```

已有可离线运行的本地 Mihomo 时，把 `MIHOMO_BIN` 设为其可执行文件绝对路径。只运行仓库提供的隔离用例。它使用临时目录、固定回环节点和临时控制端口，不需要用户订阅、真实住宅凭据或任何切换节点操作。

```bash
if [ -n "${MIHOMO_BIN:-}" ] && [ -x "$MIHOMO_BIN" ]; then
  /usr/bin/python3 -B tests/loopback.py "$MIHOMO_BIN"
else
  printf '%s\n' '未执行回环测试，请记录缺少本机 Mihomo。'
fi
```

**在临时目录构建。** `install.sh` 会把 `~/Applications/住宅 IP 助手.app` 链接到仓库的 `build` 产物。若已有安装，在原目录直接构建可能覆盖用户正在使用的应用。以下步骤只复制构建输入，不启动应用，也不安装后台。

```bash
(
  set -eu
  tmp="$(mktemp -d)"
  printf '临时构建目录  %s\n' "$tmp"
  mkdir -p "$tmp/assets"
  cp build.sh main.m control.py "$tmp/"
  cp assets/RelayHarbor.icns "$tmp/assets/"
  cd "$tmp"
  bash build.sh
  app="build/住宅 IP 助手.app"
  test -x "$app/Contents/MacOS/ClashPanel"
  plutil -lint "$app/Contents/Info.plist"
  cmp control.py "$app/Contents/Resources/control.py"
  cmp assets/RelayHarbor.icns "$app/Contents/Resources/RelayHarbor.icns"
  codesign --verify --strict "$app"
)
```

这是本机临时签名检查，不代表已公证。`install.sh` 会写入真实运行目录、替换全局脚本并重启 LaunchAgent，不能作为构建测试。AppKit 界面测试要使用临时数据和模拟控制器，不能假定把应用复制到临时目录就会隔离用户资料。实际安装与真实浏览器验证需要另外明确授权。

### 建议优先增加的回归用例

- 以固定本机测试目标同时验证 `DIRECT` 和 `REJECT`。普通请求保留订阅行为，独立请求只经过固定前置和住宅出站。覆盖顶部三种状态以及同一后台的开关往返。
- 注入入口端口冲突、控制接口超时、认证失败、配置更新中断、连接记录错配和过期长连接。用本机接收端断言未核验时没有浏览器载荷通过，不能只看界面和 HTTP 状态码。
- 用静态订阅样本覆盖不同组名、无兜底代理、自动选择、故障转移及提供器。核对原组成员和测速路径。禁止真实或模拟换节点。
- 检查仅浏览器模式下关闭最后一个开关后，原规则、模式和运行记录能否恢复。验证快速开关时不会把新连接当作旧连接一起断开。

## 第三阶段　专用浏览器的建议方向

这一阶段是产品方案，需先与用户确认再实现。**现有接入窗口关闭保护后跟随 Clash。建议新增的专用窗口关闭保护后保留窗口并阻断网络。** 两者应有清晰区分。

1. 先补真实接入状态与可理解的阻断原因。区分「开关已开启」「入口可用」「某条连接已核验」「网站实际看到的出口」。不要用一次 IP 检测推断所有请求。
2. 再考虑专用 Chrome 入口。使用单独持久的用户数据目录和独立启动入口，允许与普通 Chrome 并存。首次自行登录，不复制日常 Cookie、密码或扩展，不恢复日常标签页。只管理助手启动的专用实例。Firefox 后续使用独立个人配置。
3. 专用窗口只允许经已验证的住宅入口联网。设计配置切换时暂停放行、撤销过期连接、验证新入口再恢复。验证 IPv4、IPv6、DNS、WebRTC、HTTP/3、扩展和外部链接。系统级出站限制需要单独评审与授权，不能影响普通窗口、Clash 或其他进程。

## 交付时说明什么

向用户用中文报告完成的文件、Mac 系统与架构、Python 和 Mihomo 版本、单测结果、回环用例、临时构建位置、签名检查，以及哪些检查尚未运行。明确区分本机隔离测试和真实公网验证。说明是否改动运行环境、是否仍有暴露风险及下一步建议。只在行为发生变化时同步 [README](README.md)，尚未落地的建议留在[评审文档](docs/browser-isolation.md)。
