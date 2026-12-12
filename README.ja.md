<div align="center">
  <img src="macos/assets/logo.svg" alt="AnyPath Logo" width="72" height="72" />
  <h1>AnyPath</h1>
  <p>
    <strong>ショートカットひとつ（<code>⌘ + 2</code>）で、macOS 上のファイル・コード行・選択テキスト・Web 要素を AI がそのまま読めるプレーンテキストパスに変換。</strong>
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
    <a href="README.en.md">English</a> ·
    <strong>日本語</strong> ·
    <a href="README.ko.md">한국어</a>
  </p>
  <p>
    <a href="#プレビュー">プレビュー</a> ·
    <a href="#なぜ-anypath-か">課題と解決</a> ·
    <a href="#対応アプリ">対応アプリ</a> ·
    <a href="#ダウンロードとインストール">ダウンロードとインストール</a> ·
    <a href="#仕組み">仕組み</a> ·
    <a href="#プライバシー権限既知の制限">権限と制限</a>
  </p>
</div>

<div align="center">
  <img src="docs/media/demo.gif" alt="AnyPath デモ：ネイティブメニューバーとローカル履歴パネル" width="840" />
  <br />
  <sub>メニューバーからの即時コピー＆ドラッグ取り出し → 内蔵履歴パネルでの分類検索（<a href="docs/media/intro.mp4">4分38秒の完全紹介動画を見る</a> · <a href="docs/media/demo.mp4">ショートデモ</a>）</sub>
</div>

---

## プレビュー

### 完全紹介動画（4分38秒・解説音声＆字幕付き）

<div align="center">
  <a href="docs/media/intro.mp4">
    <img src="docs/media/intro-poster.jpg" alt="AnyPath 完全紹介動画（4分38秒）" width="840" />
  </a>
  <br />
  <sub>サムネイルをクリックして視聴：<a href="docs/media/intro.mp4"><code>docs/media/intro.mp4</code></a>（8.8 MB・Finder / VS Code 行番号 / ブラウザ要素ピッカー / チャット文脈キャプチャの実演）</sub>
</div>

<br />

<table>
  <tr>
    <td width="46%" align="center" valign="top">
      <img src="docs/media/menubar.png" alt="AnyPath macOS メニューバー" width="100%" />
      <br />
      <sub><strong>ネイティブメニューバー</strong>：番号 → SF Symbol → タイトル → 右寄せ日時（クリックでコピー / そのままドラッグ出力）</sub>
    </td>
    <td width="54%" align="center" valign="top">
      <img src="docs/media/vault-ui.png" alt="AnyPath 内蔵履歴パネル" width="100%" />
      <br />
      <sub><strong>内蔵履歴パネル（<code>http://127.0.0.1:17321/</code>）</strong>：Web / 画像 / メディア / テキスト / ファイル別に検索・ワンクリックコピー</sub>
    </td>
  </tr>
</table>

---

## なぜ AnyPath か

Antigravity・Claude Code・Cursor・Codex などの AI ツールにコンテキストを渡す際、macOS 標準のクリップボードは思わぬ邪魔をすることがあります：

| よくある課題 | 標準の `⌘C → ⌘V` | AnyPath（`⌘ + 2`） |
| --- | --- | --- |
| **大容量動画・フォルダ・NAS** | ファイルオブジェクト（`public.file-url`）として貼り付き、アップロード上限エラー | プレーンテキストの絶対パス `/Volumes/NAS/.../demo.mp4` をコピー |
| **VS Code のコード断片** | ファイル名や行番号が消える、またはファイル全体が添付されてしまう | 正確な行アンカー `/path/to/SKILL.md#L25`（複数行は `#L10-L20`）をコピー |
| **チャットやターミナルの一文** | 前後の文脈がなく、AI が意図を推測できない | `## Selected` と役割タグ付き `## Surrounding Context` を含む `.md` を保存 |
| **Web 上のエラー・UI 要素・メディア** | スクショと URL を手動で貼り、ブラウザ拡張も必要 | 拡張不要の AppleScript ピッカーで `#:~:text=` + CSS Selector + XPath を取得 |

**設計方針**：メニューバー常駐アプリ 1 つだけ。ブラウザ拡張・CLI・常駐 MCP・AI プラグインは一切不要。クリップボードには常にプレーンテキストパスだけを書き込み、読み込みは各 AI のネイティブ機能に任せます。

---

## 対応アプリ

| アプリ / シーン | 操作方法 | 出力例 |
| --- | --- | --- |
| <img src="https://api.iconify.design/ri/finder-fill.svg?color=%23007AFF" width="16" height="16" alt="Finder" /> **Finder / NAS マウント** | ファイル・フォルダを選択して `⌘2`（複数選択可） | `/Users/you/Movies/demo.mp4`（複数選択は改行区切り） |
| <img src="https://api.iconify.design/logos/visual-studio-code.svg" width="16" height="16" alt="VS Code" /> **VS Code などのエディタ** | カーソル行または選択範囲で `⌘2` | `/Users/you/project/app.py#L40-L52` |
| <img src="https://api.iconify.design/logos/chrome.svg" width="16" height="16" alt="Chrome" /> <img src="https://api.iconify.design/logos/microsoft-edge.svg" width="16" height="16" alt="Edge" /> <img src="https://api.iconify.design/simple-icons/arc.svg?color=%236366F1" width="16" height="16" alt="Arc" /> <img src="https://api.iconify.design/simple-icons/brave.svg?color=%23FB542B" width="16" height="16" alt="Brave" /> <img src="https://api.iconify.design/simple-icons/vivaldi.svg?color=%23EF3939" width="16" height="16" alt="Vivaldi" /> <img src="https://api.iconify.design/logos/safari.svg" width="16" height="16" alt="Safari" /><br/>**Chrome / Edge / Arc / Brave / Vivaldi / Safari** | テキスト選択＋`⌘2` でハイライト URL、未選択で要素ピッカー起動 | `~/.cache/anypath/captures/web_*.md`（URL・Selector・XPath・メディア URL） |
| <img src="https://api.iconify.design/simple-icons/warp.svg?color=%2301A4FF" width="16" height="16" alt="Warp" /> <img src="https://cdn.simpleicons.org/qq/12B7F5" width="16" height="16" alt="QQ" /> **Warp / ターミナル / Antigravity / QQ** | テキストを選択して `⌘2` | `~/.cache/anypath/captures/text_*.md`（`[Heading]` / `[Meta]` / `[Link]` / `[File]` / `[Text]` / `[Selected]` タグ付き） |
| <img src="https://cdn.simpleicons.org/wechat/07C160" width="16" height="16" alt="WeChat" /> <img src="https://cdn.simpleicons.org/qq/12B7F5" width="16" height="16" alt="QQ" /> **WeChat / QQ の画像・動画** | 画像選択またはローカル動画再生中に `⌘2` | 画像は `img_*.png` に保存、動画はローカルの `.mp4` 実パスを取得 |
| <img src="https://cdn.simpleicons.org/quicktime/007AFF" width="16" height="16" alt="QuickTime" /> <img src="https://cdn.simpleicons.org/vlcmediaplayer/FF8800" width="16" height="16" alt="VLC" /> **QuickTime / IINA / VLC** | ローカル動画・音声の再生中に `⌘2` | オープン中のファイルハンドル（`lsof`）から絶対パスを取得 |

> **2 通りの取り出し方**：**`⌘2 → ⌘V`** でそのまま貼り付けるか、メニューバー履歴から**クリックでコピー**または**行をそのままドラッグ＆ドロップ**してチャット欄やターミナルへ直接入力できます。
>
> **Web ピッカー操作**：ホバーでプレビュー・クリックで確定、`↑` / `W` で親要素へ拡大、`↓` / `S` で子要素へ移動、もう一度 `⌘2` でページ全体を取得、`Esc` または右クリックで終了。Open Shadow DOM 貫通および `blob:` URL 除外に対応しています。

---

## ダウンロードとインストール

### Release パッケージをダウンロード（推奨）

[**GitHub Releases**](https://github.com/m1kasaz/anypath/releases/latest) または下の直リンクからダウンロードできます：

| プラットフォーム | パッケージ / リンク | 備考 |
| --- | --- | --- |
| **macOS · Apple Silicon**（M1–M4・macOS 13+） | [**`AnyPath-0.1.0-arm64.dmg`**](https://github.com/m1kasaz/anypath/releases/download/v0.1.0/AnyPath-0.1.0-arm64.dmg)（`21 MB`） | Python ランタイム同梱・依存なしで即起動 |
| **macOS · Intel**（macOS 13+） | 下の [ソースからビルド](#ソースからビルドapple-silicon--intel) を参照 | ローカルで簡単にビルド可能 |
| **Windows 10 / 11**（x64） | [**`Schemingboy/anypath-windows`**](https://github.com/Schemingboy/anypath-windows) | [@Schemingboy](https://github.com/Schemingboy) 氏による独立した C# / .NET 8 / WPF コミュニティ移植版（MIT） |

**インストール手順（macOS `.dmg`）：**

1. **`AnyPath-0.1.0-arm64.dmg`** を開いて **`AnyPath.app`** を `Applications` フォルダへドラッグ。
2. オープンソースの ad-hoc 署名（Apple 公証なし）のため、初回起動時にブロックされた場合はターミナルで 1 回だけ実行してください：
   ```bash
   xattr -cr /Applications/AnyPath.app
   open /Applications/AnyPath.app
   ```

### ソースからビルド（Apple Silicon / Intel）

- **要件**：macOS 13+、Python 3.12+、[`uv`](https://docs.astral.sh/uv/)

```bash
git clone https://github.com/m1kasaz/anypath.git
cd anypath
uv sync
./build_app.sh          # ローカル開発版を /Applications/AnyPath.app にインストール
# または ./build_dmg.sh # Python ランタイム同梱の配布用 .dmg を生成
open /Applications/AnyPath.app
```

開発中は `./start.sh` でソースから直接起動することもできます。

### 権限の設定

1. **アクセシビリティ権限（必須・初回のみ）**：
   > **システム設定 → プライバシーとセキュリティ → アクセシビリティ** → **AnyPath** をオン
2. **ブラウザ要素ピッカーの有効化（任意）**：
   要素クリック選択や CSS Selector / XPath 取得を使う場合、ブラウザメニューで 1 回だけ有効化します（未設定でも URL・タイトル・選択テキストのフォールバック取得は動作します）：
   - **Google Chrome**：`表示 → デベロッパ → Apple Events からの JavaScript を許可`
   - **Safari**：`開発 → Apple Events からの JavaScript を許可`

---

## 仕組み

```mermaid
flowchart LR
    HK["グローバルホットキー CGEventTap (⌘2)"] --> R{"最前面アプリ"}
    R -->|Finder / クリップボード / メディア| P1["path_resolver.py\n絶対パス / lsof ハンドル"]
    R -->|VS Code / エディタ| P2["AXDocument + 行番号照合\n/path/file#L25"]
    R -->|Chrome / Safari| P3["web_injector.py\nAppleScript JS ピッカー"]
    R -->|ターミナル / チャット / 汎用アプリ| P4["AX コンテキスト抽出\nSelected + タグ付き前後文"]

    P1 & P2 & P3 & P4 --> CB["システムクリップボード\n(プレーンテキストパスのみ)"]
    P1 & P2 & P3 & P4 --> VS["~/.cache/anypath/\nhistory.json + captures/"]

    VS --> MB["メニューバー履歴\nクリックコピー / ドラッグ出力"]
    VS --> UI["内蔵履歴パネル\nhttp://127.0.0.1:17321/"]
```

<details>
<summary><strong>ディレクトリ構成と設定</strong></summary>

```text
anypath/
├── macos/
│   ├── app.py              # メニューバー本体 (rumps)、クリック＆ドラッグ行、ショートカット録音
│   ├── hotkey.py           # Quartz CGEventTap グローバルショートカット監視
│   ├── path_resolver.py    # Finder・行番号・クリップボード・メディアハンドル・AX 文脈抽出
│   ├── web_injector.py     # Chromium & Safari 向け AppleScript JS 注入
│   ├── vault_store.py      # history.json 永続化・重複排除・分類・全文検索
│   ├── local_bridge.py     # 127.0.0.1:17321 ローカルブリッジ＆履歴パネル配信
│   ├── vault_web.py        # 履歴パネル HTTP API
│   ├── config.py           # 設定読み込み＆macOS キーコード解析
│   ├── static/index.html   # 履歴パネル UI
│   └── assets/             # ベクターメニューバーアイコン＆ロゴ
├── packaging/              # 組み込み libpython ランチャー＆アイコン生成
├── tests/                  # ユニット＆回帰テスト
├── build_app.sh            # 開発用 /Applications/AnyPath.app ビルド
├── build_dmg.sh            # 独立配布用 .dmg ビルド
└── start.sh                # ソース直接起動スクリプト
```

設定ファイル：`~/.config/anypath/config.json`（デフォルト `cmd+2`、`max_history: 20`、`~/.cache/anypath/captures/` は最新 200 件を自動保持）。

</details>

---

## プライバシー・権限・既知の制限

- **完全ローカル動作**：すべての処理と保存は端末内で完結し、ローカル HTTP サーバーも `127.0.0.1:17321` のみ待受します。外部通信やテレメトリはありません。
- **最小限の権限**：グローバルショートカットと AX ツリー取得に「アクセシビリティ」、Finder / ブラウザタブ取得に任意の「オートメーション」を使用します。**画面収録権限やスクリーンショット OCR は不要です。**
- **既知の制限**：
  - **WeChat**：独自描画 UI のため AX テキストノードが公開されず、選択本文・画像・動画は取得できますが `Surrounding Context` は空になります。
  - **VS Code の重複する短い行**：同一内容の短い行（例：`return None`、`---`）がファイル内に複数ある場合、最初の一致行が返ります。文全体や複数行を選択すると正確に特定できます。
  - **未ダウンロードの QQ 動画**：再生前の動画バブルはサムネイルのみのため、一度再生してから `⌘2` を押すと `.mp4` の実パスが取得できます。

---

## 開発とテスト

```bash
.venv/bin/python -m unittest discover -s tests -v
```

- **ホットリロード**：`./build_app.sh` で作成した開発用 `/Applications/AnyPath.app` はリポジトリ内の `macos/` を直接読み込みます。Python コード修正後はアプリを再起動するだけで反映され、再署名によるアクセシビリティ権限のリセットを避けられます。
