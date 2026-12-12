<div align="center">
  <img src="macos/assets/logo.svg" alt="AnyPath Logo" width="72" height="72" />
  <h1>AnyPath</h1>
  <p>
    <strong>단축키 하나(<code>⌘ + 2</code>)로 macOS의 모든 파일, 코드 줄 번호, 화면 선택 텍스트, 웹 요소를 AI가 바로 읽을 수 있는 순수 텍스트 경로로 복사합니다.</strong>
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
    <a href="README.ja.md">日本語</a> ·
    <strong>한국어</strong>
  </p>
  <p>
    <a href="#미리보기">미리보기</a> ·
    <a href="#왜-anypath인가">문제와 해결</a> ·
    <a href="#지원-앱">지원 앱</a> ·
    <a href="#다운로드-및-설치">다운로드 및 설치</a> ·
    <a href="#동작-원리">동작 원리</a> ·
    <a href="#개인정보-권한-및-알려진-한계">권한 및 한계</a>
  </p>
</div>

<div align="center">
  <img src="docs/media/demo.gif" alt="AnyPath 데모: 네이티브 메뉴 막대와 로컬 히스토리 패널" width="840" />
  <br />
  <sub>메뉴 막대에서 원클릭 복사 및 드래그 꺼내기 → 내장 로컬 히스토리 패널 분류 검색 (<a href="docs/media/intro.mp4">4분 38초 전체 소개 영상 보기</a> · <a href="docs/media/demo.mp4">짧은 데모</a>)</sub>
</div>

---

## 미리보기

### 전체 소개 영상 (4분 38초 · 음성 해설 및 자막)

<div align="center">
  <a href="docs/media/intro.mp4">
    <img src="docs/media/intro-poster.jpg" alt="AnyPath 전체 소개 영상 (4분 38초)" width="840" />
  </a>
  <br />
  <sub>썸네일을 클릭해 전체 데모 보기: <a href="docs/media/intro.mp4"><code>docs/media/intro.mp4</code></a> (8.8 MB · Finder / VS Code 줄 번호 / 웹 요소 피커 / 채팅 문맥 캡처 실전 시연)</sub>
</div>

<br />

<table>
  <tr>
    <td width="46%" align="center" valign="top">
      <img src="docs/media/menubar.png" alt="AnyPath macOS 메뉴 막대" width="100%" />
      <br />
      <sub><strong>네이티브 메뉴 막대</strong>: 번호 → SF Symbol → 제목 → 우측 정렬 날짜/시간 (클릭 복사 / 바로 드래그 출력)</sub>
    </td>
    <td width="54%" align="center" valign="top">
      <img src="docs/media/vault-ui.png" alt="AnyPath 내장 히스토리 패널" width="100%" />
      <br />
      <sub><strong>내장 히스토리 패널 (<code>http://127.0.0.1:17321/</code>)</strong>: 웹 / 이미지 / 미디어 / 텍스트 / 파일별 필터링 및 원클릭 복사</sub>
    </td>
  </tr>
</table>

---

## 왜 AnyPath인가

Antigravity, Claude Code, Cursor, Codex 같은 AI 도구에 컨텍스트를 넘길 때 macOS 기본 클립보드는 자주 불편함을 만듭니다:

| 흔한 불편함 | 기본 `⌘C → ⌘V` | AnyPath (`⌘ + 2`) |
| --- | --- | --- |
| **대용량 영상 / 폴더 / NAS 파일** | 파일 객체(`public.file-url`)로 붙여넣어 채팅 첨부 용량 초과 오류 발생 | 순수 텍스트 절대 경로 `/Volumes/NAS/.../demo.mp4` 복사 |
| **VS Code 코드 일부** | 파일명·줄 번호가 사라지거나 파일 전체가 첨부됨 | 정확한 위치 앵커 `/path/to/SKILL.md#L25` (여러 줄은 `#L10-L20`) 복사 |
| **채팅창이나 터미널의 한 문장** | 앞뒤 문맥 없이 텍스트만 붙여넣어 AI가 맥락을 모름 | `## Selected` + 역할 태그가 붙은 `## Surrounding Context` `.md` 스냅샷 저장 |
| **웹페이지 오류 / UI 요소 / 미디어** | 스크린샷과 링크를 따로 붙이고 브라우저 확장까지 설치해야 함 | 확장 프로그램 없는 AppleScript 피커로 `#:~:text=` + CSS Selector + XPath 추출 |

**설계 원칙**: 메뉴 막대 앱 하나만 설치하면 끝입니다. 브라우저 확장, CLI, 상주 MCP 프로세스, AI 플러그인이 전혀 필요 없으며, 클립보드에는 오직 순수 텍스트 경로만 기록해 어떤 AI 도구든 기본 파일 읽기 기능으로 바로 처리할 수 있습니다.

---

## 지원 앱

| 앱 / 시나리오 | 사용 방법 | 결과 예시 |
| --- | --- | --- |
| <img src="https://api.iconify.design/ri/finder-fill.svg?color=%23007AFF" width="16" height="16" alt="Finder" /> **Finder / 마운트된 NAS** | 파일·폴더 선택 후 `⌘2` (다중 선택 지원) | `/Users/you/Movies/demo.mp4` (다중 선택 시 줄바꿈 구분) |
| <img src="https://api.iconify.design/logos/visual-studio-code.svg" width="16" height="16" alt="VS Code" /> **VS Code 및 코드 에디터** | 커서 위치 또는 코드 선택 후 `⌘2` | `/Users/you/project/app.py#L40-L52` |
| <img src="https://api.iconify.design/logos/chrome.svg" width="16" height="16" alt="Chrome" /> <img src="https://api.iconify.design/logos/microsoft-edge.svg" width="16" height="16" alt="Edge" /> <img src="https://api.iconify.design/simple-icons/arc.svg?color=%236366F1" width="16" height="16" alt="Arc" /> <img src="https://api.iconify.design/simple-icons/brave.svg?color=%23FB542B" width="16" height="16" alt="Brave" /> <img src="https://api.iconify.design/simple-icons/vivaldi.svg?color=%23EF3939" width="16" height="16" alt="Vivaldi" /> <img src="https://api.iconify.design/logos/safari.svg" width="16" height="16" alt="Safari" /><br/>**Chrome / Edge / Arc / Brave / Vivaldi / Safari** | 텍스트 선택 후 `⌘2`로 하이라이트 앵커 생성, 미선택 시 요소 피커 실행 | `~/.cache/anypath/captures/web_*.md` (URL, Selector, XPath, 미디어 링크) |
| <img src="https://api.iconify.design/simple-icons/warp.svg?color=%2301A4FF" width="16" height="16" alt="Warp" /> <img src="https://cdn.simpleicons.org/qq/12B7F5" width="16" height="16" alt="QQ" /> **Warp / 터미널 / Antigravity / QQ** | 텍스트 선택 후 `⌘2` | `~/.cache/anypath/captures/text_*.md` (`[Heading]` / `[Meta]` / `[Link]` / `[File]` / `[Text]` / `[Selected]` 컨텍스트) |
| <img src="https://cdn.simpleicons.org/wechat/07C160" width="16" height="16" alt="WeChat" /> <img src="https://cdn.simpleicons.org/qq/12B7F5" width="16" height="16" alt="QQ" /> **WeChat / QQ 이미지 및 동영상** | 이미지 선택 또는 로컬 동영상 재생 중 `⌘2` | 이미지는 `img_*.png`로 저장, 동영상은 실제 `.mp4` 경로 추출 |
| <img src="https://cdn.simpleicons.org/quicktime/007AFF" width="16" height="16" alt="QuickTime" /> <img src="https://cdn.simpleicons.org/vlcmediaplayer/FF8800" width="16" height="16" alt="VLC" /> **QuickTime / IINA / VLC** | 로컬 영상/오디오 재생 중 `⌘2` | 열려 있는 파일 핸들(`lsof`)에서 원본 절대 경로 추출 |

> **두 가지 꺼내기 방식**: **`⌘2 → ⌘V`**로 바로 붙여넣거나, 메뉴 막대에서 항목을 **클릭해 복사** 또는 **원하는 채팅창·터미널·에디터로 직접 드래그 앤 드롭**할 수 있습니다.
>
> **웹 피커 단축키**: 마우스 호버로 미리보기 후 클릭 확정, `↑` / `W` 부모 요소 확장, `↓` / `S` 자식 요소 이동, `⌘2` 한 번 더 눌러 전체 페이지 캡처, `Esc` 또는 우클릭 종료. Open Shadow DOM 탐색 및 `blob:` URL 필터링을 지원합니다.

---

## 다운로드 및 설치

### Release 패키지 직접 다운로드 (권장)

[**GitHub Releases**](https://github.com/m1kasaz/anypath/releases/latest) 또는 아래 직링크에서 바로 받을 수 있습니다:

| 플랫폼 | 패키지 / 링크 | 비고 |
| --- | --- | --- |
| **macOS · Apple Silicon** (M1–M4, macOS 13+) | [**`AnyPath-0.1.0-arm64.dmg`**](https://github.com/m1kasaz/anypath/releases/download/v0.1.0/AnyPath-0.1.0-arm64.dmg) (`21 MB`) | Python 런타임 내장, 추가 설치 없이 바로 실행 |
| **macOS · Intel** (macOS 13+) | 아래 [소스에서 직접 빌드](#소스에서-직접-빌드-apple-silicon--intel) 참고 | 로컬에서 한 번에 빌드 가능 |
| **Windows 10 / 11** (x64) | [**`Schemingboy/anypath-windows`**](https://github.com/Schemingboy/anypath-windows) | [@Schemingboy](https://github.com/Schemingboy)님이 독립 유지보수하는 C# / .NET 8 / WPF 커뮤니티 포트 (MIT) |

**설치 방법 (macOS `.dmg`):**

1. **`AnyPath-0.1.0-arm64.dmg`**를 열어 **`AnyPath.app`**을 `Applications` 폴더로 드래그합니다.
2. 오픈소스 ad-hoc 서명(Apple 공증 미적용)이므로 처음 실행 시 차단되면 터미널에서 한 번만 실행해 주세요:
   ```bash
   xattr -cr /Applications/AnyPath.app
   open /Applications/AnyPath.app
   ```

### 소스에서 직접 빌드 (Apple Silicon / Intel)

- **요구 사항**: macOS 13+, Python 3.12+, [`uv`](https://docs.astral.sh/uv/)

```bash
git clone https://github.com/m1kasaz/anypath.git
cd anypath
uv sync
./build_app.sh          # 로컬 개발용 /Applications/AnyPath.app 빌드 및 설치
# 또는 ./build_dmg.sh   # Python 런타임이 내장된 독립 배포용 .dmg 생성
open /Applications/AnyPath.app
```

개발 중에는 `./start.sh`로 소스에서 바로 실행할 수도 있습니다.

### 권한 설정

1. **손쉬운 사용 권한 (필수 · 최초 1회)**:
   > **시스템 설정 → 개인정보 보호 및 보안 → 손쉬운 사용** → **AnyPath** 활성화
2. **브라우저 요소 피커 활성화 (선택)**:
   웹 요소 선택과 CSS Selector / XPath 캡처를 사용하려면 브라우저 메뉴에서 한 번만 체크하세요 (미설정 시 URL + 제목 + 선택 텍스트 기본 모드로 동작):
   - **Google Chrome**: `보기 → 개발자 → Apple Events의 JavaScript 허용`
   - **Safari**: `개발자용 → Apple Events의 JavaScript 허용`

---

## 동작 원리

```mermaid
flowchart LR
    HK["전역 단축키 CGEventTap (⌘2)"] --> R{"활성 앱 판별"}
    R -->|Finder / 클립보드 / 미디어| P1["path_resolver.py\n절대 경로 / lsof 핸들"]
    R -->|VS Code / 에디터| P2["AXDocument + 줄 번호 매칭\n/path/file#L25"]
    R -->|Chrome / Safari| P3["web_injector.py\nAppleScript JS 피커"]
    R -->|터미널 / 메신저 / 일반 앱| P4["AX 컨텍스트 추출\nSelected + 태그 문맥"]

    P1 & P2 & P3 & P4 --> CB["시스템 클립보드\n(순수 텍스트 경로만)"]
    P1 & P2 & P3 & P4 --> VS["~/.cache/anypath/\nhistory.json + captures/"]

    VS --> MB["메뉴 막대 히스토리\n클릭 복사 / 드래그 출력"]
    VS --> UI["내장 히스토리 패널\nhttp://127.0.0.1:17321/"]
```

<details>
<summary><strong>프로젝트 구조 및 설정</strong></summary>

```text
anypath/
├── macos/
│   ├── app.py              # 메뉴 막대 메인 앱 (rumps), 클릭/드래그 행, 단축키 녹화
│   ├── hotkey.py           # Quartz CGEventTap 전역 단축키 리스너 및 디바운스
│   ├── path_resolver.py    # Finder, 에디터 줄 번호, 클립보드, 미디어 핸들, AX 컨텍스트
│   ├── web_injector.py     # Chromium & Safari용 AppleScript JS 주입
│   ├── vault_store.py      # history.json 원자적 저장, 중복 제거, 분류, 전체 검색
│   ├── local_bridge.py     # 127.0.0.1:17321 로컬 브리지 및 히스토리 패널 호스팅
│   ├── vault_web.py        # 히스토리 패널 HTTP API
│   ├── config.py           # 설정 로더 및 macOS 키코드 파서
│   ├── static/index.html   # 히스토리 패널 프론트엔드
│   └── assets/             # 벡터 메뉴 막대 아이콘 및 로고
├── packaging/              # 임베디드 libpython 런처 및 앱 아이콘 생성
├── tests/                  # 단위 테스트 및 회귀 테스트
├── build_app.sh            # 개발용 /Applications/AnyPath.app 빌드
├── build_dmg.sh            # 독립 배포용 .dmg 패키징
└── start.sh                # 소스 직접 실행 스크립트
```

설정 파일 경로는 `~/.config/anypath/config.json`입니다(기본 단축키 `cmd+2`, `max_history: 20`; `~/.cache/anypath/captures/`는 최신 200개 스냅샷 자동 유지).

</details>

---

## 개인정보, 권한 및 알려진 한계

- **100% 로컬 실행**: 모든 로직과 데이터는 로컬에서만 동작하며 내장 HTTP 서버도 `127.0.0.1:17321`만 리스닝합니다. 외부 전송이나 텔레메트리가 전혀 없습니다.
- **최소 권한**: 전역 단축키와 AX 트리 읽기를 위한 **손쉬운 사용** 권한과 선택적인 Finder/브라우저 **자동화** 권한만 사용합니다. **화면 기록 권한이나 스크린샷 OCR을 사용하지 않습니다.**
- **알려진 한계**:
  - **WeChat**: 자체 렌더링 UI 특성상 AX 텍스트 노드가 노출되지 않아 선택 텍스트·이미지·동영상은 정상 캡처되지만 `Surrounding Context`는 비어 있습니다.
  - **VS Code 중복 짧은 줄**: 파일 내에 동일한 짧은 줄(예: `return None`, `---`)이 여러 번 나오면 첫 번째 일치 줄을 반환합니다. 문장 전체나 여러 줄을 선택하면 정확히 매칭됩니다.
  - **다운로드되지 않은 QQ 동영상**: 채팅창의 미재생 동영상은 썸네일만 존재하므로 한 번 재생한 뒤 `⌘2`를 누르면 실제 `.mp4` 경로를 가져올 수 있습니다.

---

## 개발 및 테스트

```bash
.venv/bin/python -m unittest discover -s tests -v
```

- **핫 리로드**: `./build_app.sh`로 빌드한 개발용 `/Applications/AnyPath.app`은 저장소의 `macos/` 코드를 직접 불러옵니다. Python 파일을 수정한 뒤 앱만 껐다 켜면 즉시 반영되며, 재서명으로 인해 macOS 손쉬운 사용 권한이 초기화되는 일을 피할 수 있습니다.
