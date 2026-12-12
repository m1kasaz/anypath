<div align="center">
  <img src="macos/assets/logo.svg" alt="AnyPath Logo" width="72" height="72" />
  <h1>AnyPath</h1>
  <p>
    <strong>一个快捷键（<code>⌘ + 2</code>），把 macOS 上任意文件、代码行、桌面选字和网页元素变成 AI 能直接读懂的纯文本路径。</strong>
  </p>
  <p>
    <a href="https://github.com/m1kasaz/anypath/releases/latest"><img src="https://img.shields.io/github/v/release/m1kasaz/anypath?label=Release&color=10b981" alt="Latest Release" /></a>
    <img src="https://img.shields.io/badge/macOS-13%2B-000000?logo=apple&logoColor=white" alt="macOS 13+" />
    <img src="https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white" alt="Python 3.12+" />
    <img src="https://img.shields.io/badge/Zero_Plugin-Standalone_App-10b981" alt="Standalone App" />
    <img src="https://img.shields.io/badge/Local_Only-Zero_Cloud-0284c7" alt="100% Local" />
    <img src="https://img.shields.io/badge/License-MIT-blue" alt="MIT License" />
  </p>
  <p>
    <strong>简体中文</strong> ·
    <a href="README.en.md">English</a> ·
    <a href="README.ja.md">日本語</a> ·
    <a href="README.ko.md">한국어</a>
  </p>
  <p>
    <a href="#效果预览">效果预览</a> ·
    <a href="#为什么做-anypath">为什么做</a> ·
    <a href="#支持场景">支持场景</a> ·
    <a href="#下载与安装">下载与安装</a> ·
    <a href="#工作原理">工作原理</a> ·
    <a href="#权限与已知边界">权限与边界</a>
  </p>
</div>

<div align="center">
  <img src="docs/media/demo.gif" alt="AnyPath 演示动图：原生菜单栏与本地历史面板" width="840" />
  <br />
  <sub>菜单栏一键回溯与拖出路径 → 内置本地历史面板分类检索（<a href="docs/media/intro.mp4">观看 4 分 38 秒完整视频介绍</a> · <a href="docs/media/demo.mp4">短版演示</a>）</sub>
</div>

---

## 效果预览

### 完整介绍视频（4 分 38 秒 · 含语音讲解与字幕）

<div align="center">
  <a href="docs/media/intro.mp4">
    <img src="docs/media/intro-poster.jpg" alt="AnyPath 完整介绍视频（4 分 38 秒，含语音讲解与字幕）" width="840" />
  </a>
  <br />
  <sub>点击封面观看完整演示：<a href="docs/media/intro.mp4"><code>docs/media/intro.mp4</code></a>（1.1x 语速 · 中文字幕 · BGM · 8.8 MB，涵盖 Finder / VS Code 行号 / 网页拾取器 / QQ 聊天上下文等真实场景）</sub>
</div>

<br />

<table>
  <tr>
    <td width="46%" align="center" valign="top">
      <img src="docs/media/menubar.png" alt="AnyPath macOS 原生菜单栏" width="100%" />
      <br />
      <sub><strong>原生菜单栏</strong>：编号 → SF Symbol 图标 → 标题 → 贴边年月日（支持单击复制 / 按住拖出）</sub>
    </td>
    <td width="54%" align="center" valign="top">
      <img src="docs/media/vault-ui.png" alt="AnyPath 内置历史面板" width="100%" />
      <br />
      <sub><strong>内置历史面板（<code>http://127.0.0.1:17321/</code>）</strong>：按 网页 / 图片 / 媒体 / 文本 / 文件 分类检索与一键复制</sub>
    </td>
  </tr>
</table>

---

## 为什么做 AnyPath

给 AI（Antigravity、Claude Code、Cursor、Codex 等）喂上下文时，macOS 的原生剪贴板常常帮倒忙：

| 常见痛点 | 原生做法 | 按一下 AnyPath (`⌘ + 2`) |
| --- | --- | --- |
| **大视频 / 文件夹 / NAS 文件** | `⌘C → ⌘V` 触发聊天窗口上传附件、报错超限 | 写入纯文本绝对路径 `/Volumes/NAS/.../demo.mp4` |
| **VS Code 里的某段代码** | 整段复制丢文件名与行号，或拖入整份文件 | 写入精准定位 `/path/to/SKILL.md#L25`（多行自动 `#L10-L20`） |
| **聊天软件 / 终端里的一句话** | 只贴出孤立一句话，AI 看不懂前因后果 | 落盘为结构化 `.md`：`## Selected` + 带角色标签的 `## Surrounding Context` |
| **网页上的报错块 / 组件 / 媒体** | 截长图 + 贴链接，还得装浏览器插件 | 纯桌面 AppleScript 注入拾取器，输出 `#:~:text=` + CSS Selector + XPath |

**设计原则**：只装一个菜单栏 App，零浏览器扩展、零 CLI、零常驻 MCP、零 AI 插件——剪贴板严格只写纯文本路径，剩下的交给任何 AI 用原生文件工具直接读取。

---

## 支持场景

| 应用 / 场景 | 触发方式 | 捕获结果示例 |
| --- | --- | --- |
| <img src="https://api.iconify.design/ri/finder-fill.svg?color=%23007AFF" width="16" height="16" alt="Finder" /> **Finder / 挂载 NAS** | 单选或多选文件/文件夹按 `⌘2` | `/Users/you/Movies/demo.mp4`（多选按行输出） |
| <img src="https://api.iconify.design/logos/visual-studio-code.svg" width="16" height="16" alt="VS Code" /> **VS Code 等代码编辑器** | 光标所在行或框选代码按 `⌘2` | `/Users/you/project/app.py#L40-L52` |
| <img src="https://api.iconify.design/logos/chrome.svg" width="16" height="16" alt="Chrome" /> <img src="https://api.iconify.design/logos/microsoft-edge.svg" width="16" height="16" alt="Edge" /> <img src="https://api.iconify.design/simple-icons/arc.svg?color=%236366F1" width="16" height="16" alt="Arc" /> <img src="https://api.iconify.design/simple-icons/brave.svg?color=%23FB542B" width="16" height="16" alt="Brave" /> <img src="https://api.iconify.design/simple-icons/vivaldi.svg?color=%23EF3939" width="16" height="16" alt="Vivaldi" /> <img src="https://api.iconify.design/logos/safari.svg" width="16" height="16" alt="Safari" /><br/>**Chrome / Edge / Arc / Brave / Vivaldi / Safari** | 选字按 `⌘2` 生成高亮锚点；未选字开启悬浮元素拾取器 | `~/.cache/anypath/captures/web_*.md`（含 URL、Selector、XPath、媒体直链） |
| <img src="https://api.iconify.design/simple-icons/warp.svg?color=%2301A4FF" width="16" height="16" alt="Warp" /> <img src="https://cdn.simpleicons.org/qq/12B7F5" width="16" height="16" alt="QQ" /> **Warp / 终端 / Antigravity / QQ** | 选中文本按 `⌘2` | `~/.cache/anypath/captures/text_*.md`（含 `[Heading]` / `[Meta]` / `[Link]` / `[File]` / `[Text]` / `[Selected]` 标签上下文） |
| <img src="https://cdn.simpleicons.org/wechat/07C160" width="16" height="16" alt="WeChat" /> <img src="https://cdn.simpleicons.org/qq/12B7F5" width="16" height="16" alt="QQ" /> **微信 / QQ 图片与视频** | 选中图片或播放本地视频按 `⌘2` | 图片落盘为 `img_*.png`；本地视频直接提取真实 `.mp4` 路径 |
| <img src="https://cdn.simpleicons.org/quicktime/007AFF" width="16" height="16" alt="QuickTime" /> <img src="https://cdn.simpleicons.org/vlcmediaplayer/FF8800" width="16" height="16" alt="VLC" /> **QuickTime / IINA / VLC** | 播放本地音视频时按 `⌘2` | 通过打开文件句柄提取原视频绝对路径 |

> **两种取出方式**：按 **`⌘2 → ⌘V`** 直接粘贴；或者点开顶部菜单栏，**单击**某条历史记录复制路径，或**按住直接拖出**到任意聊天框 / 终端 / 编辑器松手填入。
>
> **网页拾取器快捷键**：悬停预览，点击确认；`↑` / `W` 扩大到父容器，`↓` / `S` 回到子元素，再按一次 `⌘2` 抓取整页链接，`Esc` 或右键退出。支持穿透开放 Shadow DOM，自动过滤无效的 `blob:` 地址。

---

## 下载与安装

### 直接下载 Release 安装包（推荐）

前往 [**GitHub Releases**](https://github.com/m1kasaz/anypath/releases/latest) 或直接点击下方直链下载：

| 平台 | 下载包 / 入口 | 说明 |
| --- | --- | --- |
| **macOS · Apple Silicon**（M1 / M2 / M3 / M4，macOS 13+） | [**`AnyPath-0.1.0-arm64.dmg`**](https://github.com/m1kasaz/anypath/releases/download/v0.1.0/AnyPath-0.1.0-arm64.dmg)（`21 MB`） | 内置 Python 运行时，开箱即用，零依赖 |
| **macOS · Intel**（macOS 13+） | 见下方 [从源码构建](#从源码构建apple-silicon--intel) | 暂未预构建 x86_64 `.dmg`，可本地一键打包 |
| **Windows 10 / 11**（x64） | [**`Schemingboy/anypath-windows`**](https://github.com/Schemingboy/anypath-windows) | 社区开发者 [@Schemingboy](https://github.com/Schemingboy) 基于 MIT 独立维护的 C# / .NET 8 / WPF 原生移植版 |

**安装步骤（macOS `.dmg`）：**

1. 下载并双击打开 **`AnyPath-0.1.0-arm64.dmg`**，将 **`AnyPath.app`** 拖进 `Applications` 文件夹。
2. 首次打开若 macOS 提示“无法验证开发者”（开源项目未购买 Apple 公证证书），在终端执行一次即可放行：
   ```bash
   xattr -cr /Applications/AnyPath.app
   open /Applications/AnyPath.app
   ```

### 从源码构建（Apple Silicon / Intel）

- **环境要求**：macOS 13+、Python 3.12+、[`uv`](https://docs.astral.sh/uv/)

```bash
git clone https://github.com/m1kasaz/anypath.git
cd anypath
uv sync
./build_app.sh          # 编译本地开发版并安装到 /Applications/AnyPath.app
# 或 ./build_dmg.sh     # 打包内置 Python 运行时的独立可分发 .dmg
open /Applications/AnyPath.app
```

临时开发调试也可以直接运行 `./start.sh`。

### 授予权限

1. **「辅助功能」权限（必需，仅首次）**：
   > **系统设置 → 隐私与安全性 → 辅助功能** → 开启 **AnyPath**
2. **开启浏览器元素拾取（可选）**：
   如果希望在浏览器里使用悬浮元素点选和 CSS Selector / XPath 捕获（而非仅抓取 URL + 标题 + 选字），勾选一次浏览器菜单即可：
   - **Google Chrome**：`查看 → 开发者 → 允许 Apple 事件中的 JavaScript`（英文：`View → Developer → Allow JavaScript from Apple Events`）
   - **Safari**：`开发 → 允许来自 Apple 事件的 JavaScript`

---

## 工作原理

```mermaid
flowchart LR
    HK["全局热键 CGEventTap (⌘2)"] --> R{"当前前台应用"}
    R -->|Finder / 剪贴板 / 媒体| P1["path_resolver.py\n绝对路径 / lsof 句柄"]
    R -->|VS Code / 编辑器| P2["AXDocument + 行号匹配\n/path/file#L25"]
    R -->|Chrome / Safari| P3["web_injector.py\nAppleScript JS 拾取器"]
    R -->|终端 / 聊天 / 通用 App| P4["AX 上下文提取\nSelected + Tagged Context"]

    P1 & P2 & P3 & P4 --> CB["系统剪贴板\n(仅纯文本路径)"]
    P1 & P2 & P3 & P4 --> VS["~/.cache/anypath/\nhistory.json + captures/"]

    VS --> MB["菜单栏历史\n单击复制 / 按住拖出"]
    VS --> UI["内置历史面板\nhttp://127.0.0.1:17321/"]
```

<details>
<summary><strong>目录结构</strong></summary>

```text
anypath/
├── macos/
│   ├── app.py              # 菜单栏主程序 (rumps)、历史单击/拖出、快捷键录制
│   ├── hotkey.py           # Quartz CGEventTap 全局快捷键监听与防抖
│   ├── path_resolver.py    # Finder / 编辑器行号 / 剪贴板 / 媒体句柄 / AX 上下文提取
│   ├── web_injector.py     # Chromium & Safari 纯桌面 AppleScript JS 注入与降级捕获
│   ├── vault_store.py      # 原子化 history.json 存储、去重、分类与全文搜索
│   ├── local_bridge.py     # 127.0.0.1:17321 本地回环桥接服务与内置历史面板
│   ├── vault_web.py        # 内置历史面板 HTTP API
│   ├── config.py           # 配置加载与 macOS 键码解析
│   ├── static/index.html   # 可视化历史面板前端
│   └── assets/             # 矢量菜单栏图标与 Logo
├── packaging/
│   ├── launcher.c          # 嵌入式 libpython 原生 Mach-O 启动器
│   └── make_icns.py        # AppIcon.icns 生成脚本
├── tests/                  # 单元测试与边界回归测试
├── build_app.sh            # 构建本地开发版 /Applications/AnyPath.app
├── build_dmg.sh            # 打包内置 Python 运行时的独立可分发 .dmg
└── start.sh                # 开发模式直接启动脚本
```

</details>

<details>
<summary><strong>配置项（<code>~/.config/anypath/config.json</code>）</strong></summary>

```json
{
  "hotkey_spec": "cmd+2",
  "hotkey_keycode": 19,
  "hotkey_modifiers": ["command"],
  "hotkey_label": "⌘2",
  "bridge_host": "127.0.0.1",
  "bridge_port": 17321,
  "max_history": 20,
  "quote_paths_with_spaces": false,
  "enable_notifications": true
}
```

- 也可直接在菜单栏点击「偏好设置 → 录制快捷键」，无需手改 JSON。
- `max_history` 控制 `history.json` 滚动保留条数（默认 20）；`~/.cache/anypath/captures/` 自动保留最近 200 个快照文件。

</details>

---

## 权限与已知边界

- **本地隐私**：所有逻辑与存储均在本机运行，本地 HTTP 服务仅监听 `127.0.0.1:17321`，无任何外网请求或遥测。
- **最小权限**：需要「辅助功能」监听全局快捷键与读取 AX 节点；可选「自动化」读取 Finder / 浏览器标签页。**不需要「屏幕录制」权限，不做截屏 OCR**。
- **已知边界**：
  - **微信**：采用自绘界面，系统 AX 树不暴露聊天节点；选中文本正文与本地图片/视频均可正常捕获，但 `Surrounding Context` 为空。
  - **VS Code 重复短行**：行号通过文本内容匹配，若同一文件存在多处完全相同的短行（如 `return None`、`---`），会定位到首次出现的行号；选中整句或多行时可精确命中。
  - **QQ 未下载视频**：聊天流里的未点开视频气泡本地只有缩略图，点开播放一次后再按 `⌘2` 即可拿到真实 `.mp4` 路径。

---

## 开发与测试

```bash
# 运行完整单元测试（覆盖路径解析、行号定位、Web 注入 JS 语法、历史去重与面板 API）
.venv/bin/python -m unittest discover -s tests -v
```

- **热重载提示**：`/Applications/AnyPath.app` 直接加载仓库中的 `macos/*.py`。修改 Python 源码后只需退出并重新打开 `AnyPath.app` 即可生效，**无需重新运行 `./build_app.sh`**（避免重新签名导致 macOS 重置辅助功能授权）。
