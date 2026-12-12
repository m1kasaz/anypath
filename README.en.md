<div align="center">
  <img src="macos/assets/logo.svg" alt="AnyPath Logo" width="72" height="72" />
  <h1>AnyPath</h1>
  <p>
    <strong>One macOS shortcut (<code>⌘ + 2</code>) to turn any file, code line, desktop selection, or webpage element into a clean plain-text path for AI tools.</strong>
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
    <a href="README.md">简体中文</a> ·
    <strong>English</strong> ·
    <a href="README.ja.md">日本語</a> ·
    <a href="README.ko.md">한국어</a>
  </p>
  <p>
    <a href="#preview">Preview</a> ·
    <a href="#why-anypath">Why AnyPath</a> ·
    <a href="#supported-apps">Supported Apps</a> ·
    <a href="#download--install">Download &amp; Install</a> ·
    <a href="#how-it-works">How It Works</a> ·
    <a href="#privacy-permissions--known-limits">Permissions &amp; Limits</a>
  </p>
</div>

<div align="center">
  <img src="docs/media/demo.gif" alt="AnyPath demo: native menu bar and local history vault" width="840" />
  <br />
  <sub>Instant recall &amp; drag-out from the menu bar → built-in local history viewer (<a href="docs/media/intro.mp4">Watch 4m38s Full Walkthrough</a> · <a href="docs/media/demo.mp4">Short Clip</a>)</sub>
</div>

---

## Preview

### Full Walkthrough Video (4m38s · Voiceover &amp; Chinese Subtitles)

<div align="center">
  <a href="docs/media/intro.mp4">
    <img src="docs/media/intro-poster.jpg" alt="AnyPath Full Walkthrough Video (4m38s)" width="840" />
  </a>
  <br />
  <sub>Click the cover to watch the full demo: <a href="docs/media/intro.mp4"><code>docs/media/intro.mp4</code></a> (8.8 MB · 1.1x pace · real-world walkthrough covering Finder, VS Code line anchors, browser element picker, and chat context capture)</sub>
</div>

<br />

<table>
  <tr>
    <td width="46%" align="center" valign="top">
      <img src="docs/media/menubar.png" alt="AnyPath native macOS menu bar" width="100%" />
      <br />
      <sub><strong>Native Menu Bar</strong>: Index → SF Symbol → Title → Edge-aligned timestamp (click to copy or drag out directly)</sub>
    </td>
    <td width="54%" align="center" valign="top">
      <img src="docs/media/vault-ui.png" alt="AnyPath built-in history viewer" width="100%" />
      <br />
      <sub><strong>Built-in History Viewer (<code>http://127.0.0.1:17321/</code>)</strong>: Filter by Web / Image / Media / Text / File and copy with one click</sub>
    </td>
  </tr>
</table>

---

## Why AnyPath

When feeding context to AI assistants (Antigravity, Claude Code, Cursor, Codex, etc.), the default macOS clipboard often gets in the way:

| Common Friction | Native `⌘C → ⌘V` | Press AnyPath (`⌘ + 2`) |
| --- | --- | --- |
| **Large videos / folders / NAS files** | Pastes a file object (`public.file-url`), triggering chat upload limits or errors | Copies a pure plain-text absolute path `/Volumes/NAS/.../demo.mp4` |
| **Code snippets in VS Code** | Loses filename & line numbers, or uploads the entire source file | Copies a precise locator `/path/to/SKILL.md#L25` (or `#L10-L20` for multi-line) |
| **A line in chat or terminal** | Pastes isolated words with zero surrounding context | Saves a structured `.md` snapshot: `## Selected` + role-tagged `## Surrounding Context` |
| **Web errors / UI components / media** | Requires screenshots, links, and installing a browser extension | Pure-desktop AppleScript element picker outputting `#:~:text=` + CSS Selector + XPath |

**Design philosophy**: One standalone menu bar app — zero browser extensions, zero CLI setup, zero resident MCP daemons, zero AI plugins. The clipboard strictly holds plain-text paths so any AI tool can read the target natively.

---

## Supported Apps

| App / Scenario | How to Trigger | Example Output |
| --- | --- | --- |
| <img src="https://api.iconify.design/ri/finder-fill.svg?color=%23007AFF" width="16" height="16" alt="Finder" /> **Finder / Mounted NAS** | Select one or more files/folders and press `⌘2` | `/Users/you/Movies/demo.mp4` (one path per line for multi-select) |
| <img src="https://api.iconify.design/logos/visual-studio-code.svg" width="16" height="16" alt="VS Code" /> **VS Code &amp; Code Editors** | Place cursor or highlight code and press `⌘2` | `/Users/you/project/app.py#L40-L52` |
| <img src="https://api.iconify.design/logos/chrome.svg" width="16" height="16" alt="Chrome" /> <img src="https://api.iconify.design/logos/microsoft-edge.svg" width="16" height="16" alt="Edge" /> <img src="https://api.iconify.design/simple-icons/arc.svg?color=%236366F1" width="16" height="16" alt="Arc" /> <img src="https://api.iconify.design/simple-icons/brave.svg?color=%23FB542B" width="16" height="16" alt="Brave" /> <img src="https://api.iconify.design/simple-icons/vivaldi.svg?color=%23EF3939" width="16" height="16" alt="Vivaldi" /> <img src="https://api.iconify.design/logos/safari.svg" width="16" height="16" alt="Safari" /><br/>**Chrome / Edge / Arc / Brave / Vivaldi / Safari** | Highlight text + `⌘2` for text-fragment anchor; no selection opens visual element picker | `~/.cache/anypath/captures/web_*.md` (URL, Selector, XPath, media URLs) |
| <img src="https://api.iconify.design/simple-icons/warp.svg?color=%2301A4FF" width="16" height="16" alt="Warp" /> <img src="https://cdn.simpleicons.org/qq/12B7F5" width="16" height="16" alt="QQ" /> **Warp / Terminal / Antigravity / QQ** | Highlight text and press `⌘2` | `~/.cache/anypath/captures/text_*.md` (`[Heading]` / `[Meta]` / `[Link]` / `[File]` / `[Text]` / `[Selected]` context) |
| <img src="https://cdn.simpleicons.org/wechat/07C160" width="16" height="16" alt="WeChat" /> <img src="https://cdn.simpleicons.org/qq/12B7F5" width="16" height="16" alt="QQ" /> **WeChat / QQ Images &amp; Videos** | Select an image or open a local video and press `⌘2` | Saves image to `img_*.png`; resolves local `.mp4` path directly |
| <img src="https://cdn.simpleicons.org/quicktime/007AFF" width="16" height="16" alt="QuickTime" /> <img src="https://cdn.simpleicons.org/vlcmediaplayer/FF8800" width="16" height="16" alt="VLC" /> **QuickTime / IINA / VLC** | Press `⌘2` while playing a local video/audio file | Extracts the real absolute media path from open file handles (`lsof`) |

> **Two ways to use captured paths**: Press **`⌘2 → ⌘V`** to paste anywhere, or open the menu bar dropdown and **click** to copy or **drag a row directly** into any chat box, terminal, or editor.
>
> **Web picker controls**: Hover to inspect, click to capture; `↑` / `W` expands to parent, `↓` / `S` steps into child, press `⌘2` again to capture the whole page, `Esc` or right-click to exit. Pierces open Shadow DOM and automatically filters out `blob:` URLs.

---

## Download &amp; Install

### Download Release Package (Recommended)

Grab the latest build from [**GitHub Releases**](https://github.com/m1kasaz/anypath/releases/latest) or download directly below:

| Platform | Package / Link | Notes |
| --- | --- | --- |
| **macOS · Apple Silicon** (M1–M4, macOS 13+) | [**`AnyPath-0.1.0-arm64.dmg`**](https://github.com/m1kasaz/anypath/releases/download/v0.1.0/AnyPath-0.1.0-arm64.dmg) (`21 MB`) | Self-contained bundle with embedded Python runtime |
| **macOS · Intel** (macOS 13+) | See [Build from Source](#build-from-source-apple-silicon--intel) below | Build locally in one command |
| **Windows 10 / 11** (x64) | [**`Schemingboy/anypath-windows`**](https://github.com/Schemingboy/anypath-windows) | Independent native C# / .NET 8 / WPF community port by [@Schemingboy](https://github.com/Schemingboy) (MIT) |

**Install steps (macOS `.dmg`):**

1. Download and open **`AnyPath-0.1.0-arm64.dmg`**, then drag **`AnyPath.app`** into `Applications`.
2. Because this open-source app is ad-hoc signed (not Apple-notarized), clear the quarantine flag once on first launch:
   ```bash
   xattr -cr /Applications/AnyPath.app
   open /Applications/AnyPath.app
   ```

### Build from Source (Apple Silicon &amp; Intel)

- **Requirements**: macOS 13+, Python 3.12+, [`uv`](https://docs.astral.sh/uv/)

```bash
git clone https://github.com/m1kasaz/anypath.git
cd anypath
uv sync
./build_app.sh          # Build dev bundle and install to /Applications/AnyPath.app
# or ./build_dmg.sh     # Package a self-contained portable .dmg with embedded Python
open /Applications/AnyPath.app
```

You can also run directly from source during development with `./start.sh`.

### Permissions

1. **Accessibility (Required, one-time)**:
   > **System Settings → Privacy &amp; Security → Accessibility** → Enable **AnyPath**
2. **Browser Element Picker (Optional)**:
   To enable visual element picking and CSS Selector / XPath capture in browsers (otherwise falls back to URL + Title + selected text), toggle once:
   - **Google Chrome**: `View → Developer → Allow JavaScript from Apple Events`
   - **Safari**: `Develop → Allow JavaScript from Apple Events`

---

## How It Works

```mermaid
flowchart LR
    HK["Global Hotkey CGEventTap (⌘2)"] --> R{"Frontmost App"}
    R -->|Finder / Clipboard / Media| P1["path_resolver.py\nAbsolute path / lsof handle"]
    R -->|VS Code / Editors| P2["AXDocument + line match\n/path/file#L25"]
    R -->|Chrome / Safari| P3["web_injector.py\nAppleScript JS picker"]
    R -->|Terminal / Chat / Apps| P4["AX Context Extractor\nSelected + Tagged Context"]

    P1 & P2 & P3 & P4 --> CB["System Clipboard\n(Plain text path only)"]
    P1 & P2 & P3 & P4 --> VS["~/.cache/anypath/\nhistory.json + captures/"]

    VS --> MB["Menu Bar History\nClick to copy / Drag out"]
    VS --> UI["Built-in History UI\nhttp://127.0.0.1:17321/"]
```

<details>
<summary><strong>Project Structure</strong></summary>

```text
anypath/
├── macos/
│   ├── app.py              # Menu bar controller (rumps), click/drag rows, shortcut recorder
│   ├── hotkey.py           # Quartz CGEventTap global shortcut listener & debounce
│   ├── path_resolver.py    # Finder, editor line anchors, clipboard, media handles, AX context
│   ├── web_injector.py     # Pure-desktop Chromium & Safari AppleScript JS injection
│   ├── vault_store.py      # Atomic history.json store, deduplication, categories, search
│   ├── local_bridge.py     # 127.0.0.1:17321 loopback bridge & built-in history UI host
│   ├── vault_web.py        # Built-in history viewer HTTP API
│   ├── config.py           # Config loader & macOS virtual keycode parser
│   ├── static/index.html   # Built-in history viewer frontend
│   └── assets/             # Vector menu bar icon & app logo
├── packaging/
│   ├── launcher.c          # Embedded libpython native Mach-O launcher (dev & standalone)
│   └── make_icns.py        # AppIcon.icns generator
├── tests/                  # Unit & regression tests
├── build_app.sh            # Build local dev /Applications/AnyPath.app
├── build_dmg.sh            # Package self-contained portable .dmg
└── start.sh                # Run directly from source
```

</details>

<details>
<summary><strong>Configuration (<code>~/.config/anypath/config.json</code>)</strong></summary>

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

- You can record a new shortcut directly from the menu bar without editing JSON.
- `max_history` sets the rolling history limit (default: 20); `~/.cache/anypath/captures/` automatically keeps the 200 most recent snapshots.

</details>

---

## Privacy, Permissions &amp; Known Limits

- **100% Local**: Everything runs locally; the internal HTTP bridge listens strictly on `127.0.0.1:17321` with zero telemetry or cloud requests.
- **Minimal Permissions**: Requires **Accessibility** for the global hotkey and AX tree reading; optional **Automation** for Finder and browser tabs. **No Screen Recording permission and no screenshot OCR.**
- **Known Limits**:
  - **WeChat**: Uses a custom-drawn UI that does not expose Accessibility text nodes; selected text, images, and local videos capture normally, while `Surrounding Context` remains empty.
  - **Duplicate short lines in VS Code**: Line matching locates the first match for repeated short lines (e.g., `return None` or `---`); selecting a full sentence or multiple lines resolves accurately.
  - **Undownloaded QQ videos**: Video bubbles only store thumbnails locally until played; open the video once and press `⌘2` to capture the real `.mp4` path.

---

## Development &amp; Testing

```bash
# Run the full test suite
.venv/bin/python -m unittest discover -s tests -v
```

- **Hot reload**: A dev build created via `./build_app.sh` loads live sources from `macos/`. After editing Python files, simply quit and reopen `AnyPath.app` — no need to rebuild or re-sign (which preserves macOS Accessibility trust).
