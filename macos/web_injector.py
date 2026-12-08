"""Pure-desktop browser integration via AppleScript JS injection (no Chrome extension needed).

Supports Chromium browsers (Chrome, Arc, Edge, Brave, Vivaldi) and Safari:
- When "Allow JavaScript from Apple Events" is enabled in the browser, injects the
  visual element picker / text-highlight anchor / media extractor directly into the tab.
- Uses dual-channel return (localhost POST + clipboard CSP fallback) so strict-CSP sites
  like GitHub always succeed.
- If the browser's Apple Events JS switch is still off, gracefully falls back to
  AppleScript URL/Title + Cmd+C selection + AX surrounding context.
"""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
from urllib.parse import quote

from .path_resolver import (
    extract_ax_surrounding_context,
    get_active_window_attrs,
    get_clipboard_plain_text,
    save_web_capture,
    simulate_cmd_c_and_wait,
)

CLIPBOARD_MAGIC_PREFIX = "<!--ANYPATH_WEB_PAYLOAD-->\n"

# Map macOS bundle IDs -> (AppleScript application name, engine kind)
SUPPORTED_BROWSERS: dict[str, tuple[str, str]] = {
    "com.google.Chrome": ("Google Chrome", "chromium"),
    "com.google.Chrome.beta": ("Google Chrome Beta", "chromium"),
    "com.google.Chrome.canary": ("Google Chrome Canary", "chromium"),
    "com.microsoft.edgemac": ("Microsoft Edge", "chromium"),
    "company.thebrowser.Browser": ("Arc", "chromium"),
    "com.brave.Browser": ("Brave Browser", "chromium"),
    "com.vivaldi.Vivaldi": ("Vivaldi", "chromium"),
    "com.operasoftware.Opera": ("Opera", "chromium"),
    "org.chromium.Chromium": ("Chromium", "chromium"),
    "com.apple.Safari": ("Safari", "safari"),
}


@dataclass
class BrowserCaptureOutcome:
    """Outcome of triggering AnyPath while a supported browser is active."""

    status: str  # injected | fallback_captured | unsupported | error
    saved_path: str = ""
    label: str = ""
    source: str = "web-page"
    needs_js_permission: bool = False
    browser_name: str = ""
    error_message: str = ""


def is_supported_browser(bundle_id: str) -> bool:
    return bundle_id in SUPPORTED_BROWSERS


def encode_text_fragment_part(text: str) -> str:
    return quote(text, safe="").replace("-", "%2D").replace(",", "%2C")


def build_text_fragment_url(base_url: str, selected_text: str) -> str:
    base = base_url.split("#")[0]
    clean = " ".join(selected_text.split()).strip()
    if not clean:
        return base_url
    if len(clean) <= 56 and "\n" not in selected_text and "\r" not in selected_text:
        return f"{base}#:~:text={encode_text_fragment_part(clean)}"

    words = clean.split(" ")
    if len(words) >= 8:
        start = " ".join(words[:4])
        end = " ".join(words[-4:])
        return f"{base}#:~:text={encode_text_fragment_part(start)},{encode_text_fragment_part(end)}"

    start = clean[:14].strip()
    end = clean[-14:].strip()
    if start and end and start != end:
        return f"{base}#:~:text={encode_text_fragment_part(start)},{encode_text_fragment_part(end)}"
    return f"{base}#:~:text={encode_text_fragment_part(clean[:48])}"


def parse_clipboard_web_payload(clip_text: str) -> dict | None:
    """Parse CSP-fallback clipboard payload written by the injected page script."""
    if not clip_text or not clip_text.startswith(CLIPBOARD_MAGIC_PREFIX):
        return None
    raw_json = clip_text[len(CLIPBOARD_MAGIC_PREFIX) :].strip()
    try:
        data = json.loads(raw_json)
        if isinstance(data, dict) and data.get("text"):
            return data
    except json.JSONDecodeError:
        return None
    return None


def build_injected_js(bridge_url: str, hotkey_label: str) -> str:
    """Return self-contained JS that installs (once) and triggers the visual web picker."""
    cfg_json = json.dumps(
        {
            "bridgeUrl": bridge_url,
            "hotkeyLabel": hotkey_label,
            "magicPrefix": CLIPBOARD_MAGIC_PREFIX,
        },
        ensure_ascii=False,
    )
    return f"""
(() => {{
  const CFG = {cfg_json};
  if (window.__ANYPATH_DESKTOP_API__) {{
    window.__ANYPATH_DESKTOP_API__.trigger(CFG);
    return "ok";
  }}

  const HOST_ID = "__anypath_desktop_host__";
  const STABLE_ATTRS = ["data-testid", "data-test", "data-cy", "aria-label", "name", "role"];

  let activeCfg = CFG;
  let pickerActive = false;
  let hoveredEl = null;
  let navStack = [];
  let shadowRoot = null;
  let overlayBox = null;
  let labelBox = null;
  let toastBox = null;
  let toastTimer = null;

  function ensureUI() {{
    if (shadowRoot && document.getElementById(HOST_ID)) return;
    const host = document.createElement("div");
    host.id = HOST_ID;
    host.style.cssText = "position:fixed;inset:0;z-index:2147483647;pointer-events:none;all:initial;";
    document.documentElement.appendChild(host);
    shadowRoot = host.attachShadow({{ mode: "open" }});
    const style = document.createElement("style");
    style.textContent = `
      .ap-box {{
        position: fixed; display: none; pointer-events: none;
        border: 2px solid #0ea5e9; background: rgba(14, 165, 233, 0.14);
        border-radius: 4px; box-shadow: 0 0 0 1px rgba(255,255,255,0.65), 0 6px 20px rgba(14,165,233,0.22);
        transition: all 40ms ease-out; box-sizing: border-box;
      }}
      .ap-label {{
        position: fixed; display: none; pointer-events: none; max-width: 520px;
        padding: 5px 10px; border-radius: 7px; background: rgba(15, 23, 42, 0.94);
        color: #f8fafc; font: 12px/1.4 -apple-system, BlinkMacSystemFont, "SF Pro Text", "PingFang SC", monospace;
        box-shadow: 0 8px 24px rgba(0,0,0,0.28); white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
      }}
      .ap-badge {{
        display: inline-block; padding: 1px 5px; margin-right: 6px; border-radius: 4px;
        background: #0284c7; color: #fff; font-weight: 600; font-size: 11px;
      }}
      .ap-hint {{ color: #94a3b8; margin-left: 8px; font-size: 11px; }}
      .ap-toast {{
        position: fixed; top: 16px; right: 16px; display: none; pointer-events: none;
        max-width: 420px; padding: 10px 14px; border-radius: 10px;
        background: rgba(15, 23, 42, 0.94); color: #f8fafc;
        border: 1px solid rgba(56, 189, 248, 0.45);
        font: 13px/1.45 -apple-system, BlinkMacSystemFont, "SF Pro Text", "PingFang SC", sans-serif;
        box-shadow: 0 12px 30px rgba(0,0,0,0.3);
      }}
      .ap-toast-title {{ font-weight: 600; color: #38bdf8; margin-bottom: 2px; }}
      .ap-toast-body {{ color: #e2e8f0; font-size: 12px; word-break: break-all; }}
    `;
    overlayBox = document.createElement("div"); overlayBox.className = "ap-box";
    labelBox = document.createElement("div"); labelBox.className = "ap-label";
    toastBox = document.createElement("div"); toastBox.className = "ap-toast";
    shadowRoot.append(style, overlayBox, labelBox, toastBox);
  }}

  function showToast(title, detail) {{
    ensureUI();
    toastBox.innerHTML = "";
    const t = document.createElement("div"); t.className = "ap-toast-title"; t.textContent = title;
    const b = document.createElement("div"); b.className = "ap-toast-body";
    b.textContent = detail.length > 140 ? detail.slice(0, 137) + "..." : detail;
    toastBox.append(t, b);
    toastBox.style.display = "block";
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {{ if (toastBox) toastBox.style.display = "none"; }}, 2200);
  }}

  async function writeClipboardFallback(text) {{
    try {{
      await navigator.clipboard.writeText(text);
      return true;
    }} catch (_e) {{
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.cssText = "position:fixed;left:-9999px;top:-9999px;opacity:0;";
      document.body.appendChild(ta);
      ta.select();
      let ok = false;
      try {{ ok = document.execCommand("copy"); }} catch (_e2) {{ ok = false; }}
      ta.remove();
      return ok;
    }}
  }}

  async function deliverPayload(payload, toastTitle, fallbackDetail) {{
    try {{
      const resp = await fetch(activeCfg.bridgeUrl, {{
        method: "POST",
        headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify(payload)
      }});
      if (resp.ok) {{
        const data = await resp.json();
        showToast(toastTitle, (data && data.short_path) || fallbackDetail);
        return;
      }}
    }} catch (_err) {{
      // CSP blocked localhost fetch -> deliver via magic clipboard envelope for AnyPath.app
    }}
    await writeClipboardFallback(activeCfg.magicPrefix + JSON.stringify(payload));
    showToast(toastTitle, fallbackDetail);
  }}

  function cleanText(raw, maxLen = 240) {{
    const s = String(raw || "").replace(/\\s+/g, " ").trim();
    if (!s) return "";
    return s.length > maxLen ? s.slice(0, maxLen - 3) + "..." : s;
  }}

  function encFrag(t) {{
    return encodeURIComponent(t).replace(/-/g, "%2D").replace(/,/g, "%2C");
  }}

  function buildFragUrl(rawUrl, selectedText) {{
    const base = rawUrl.split("#")[0];
    const clean = String(selectedText || "").replace(/\\s+/g, " ").trim();
    if (!clean) return rawUrl;
    if (clean.length <= 56 && !/[\\r\\n]/.test(selectedText)) {{
      return `${{base}}#:~:text=${{encFrag(clean)}}`;
    }}
    const words = clean.split(" ").filter(Boolean);
    if (words.length >= 8) {{
      return `${{base}}#:~:text=${{encFrag(words.slice(0,4).join(" "))}},${{encFrag(words.slice(-4).join(" "))}}`;
    }}
    const s = clean.slice(0, 14).trim(), e = clean.slice(-14).trim();
    if (s && e && s !== e) return `${{base}}#:~:text=${{encFrag(s)}},${{encFrag(e)}}`;
    return `${{base}}#:~:text=${{encFrag(clean.slice(0, 48))}}`;
  }}

  function isUnique(sel) {{
    try {{ return document.querySelectorAll(sel).length === 1; }} catch (_e) {{ return false; }}
  }}
  function stableId(id) {{
    return Boolean(id && id.length <= 64 && !/^\\d+$/.test(id) && !/^:r[0-9a-z]+:$/i.test(id));
  }}
  function stableClasses(el) {{
    if (!el.classList || !el.classList.length) return [];
    const out = [];
    for (const c of el.classList) {{
      if (!c || c.length > 40 || /[:[\\]()/!@%]/.test(c) || /^(css|sc|jsx|emotion)-[a-z0-9]+$/i.test(c)) continue;
      out.push(c);
      if (out.length >= 2) break;
    }}
    return out;
  }}

  function buildSelector(el) {{
    if (!el || el.nodeType !== 1) return "";
    if (el === document.body) return "body";
    if (stableId(el.id)) {{
      const s = `#${{CSS.escape(el.id)}}`;
      if (isUnique(s)) return s;
    }}
    const tag = el.tagName.toLowerCase();
    for (const a of STABLE_ATTRS) {{
      const v = el.getAttribute(a);
      if (v && v.length <= 64) {{
        const s = `${{tag}}[${{a}}="${{CSS.escape(v)}}"]`;
        if (isUnique(s)) return s;
      }}
    }}
    const segs = [];
    let cur = el;
    while (cur && cur.nodeType === 1 && cur !== document.documentElement) {{
      const ct = cur.tagName.toLowerCase();
      if (stableId(cur.id)) {{
        segs.unshift(`#${{CSS.escape(cur.id)}}`);
        if (isUnique(segs.join(" > "))) return segs.join(" > ");
        break;
      }}
      let part = ct + stableClasses(cur).map((c) => `.${{CSS.escape(c)}}`).join("");
      const p = cur.parentElement;
      if (p) {{
        const sibs = Array.from(p.children).filter((x) => x.tagName === cur.tagName);
        if (sibs.length > 1) part += `:nth-of-type(${{sibs.indexOf(cur) + 1}})`;
      }}
      segs.unshift(part);
      if (isUnique(segs.join(" > "))) return segs.join(" > ");
      cur = p;
      if (segs.length >= 8) break;
    }}
    return segs.join(" > ");
  }}

  function buildXPath(el) {{
    if (!el || el.nodeType !== 1) return "";
    const parts = [];
    let cur = el;
    while (cur && cur.nodeType === 1) {{
      if (stableId(cur.id) && isUnique(`#${{CSS.escape(cur.id)}}`)) {{
        parts.unshift(`//*[@id="${{cur.id.replace(/"/g, '\\\\"')}}"]`);
        return parts.join("/");
      }}
      const tag = cur.tagName.toLowerCase();
      let idx = 1, s = cur.previousElementSibling;
      while (s) {{ if (s.tagName === cur.tagName) idx++; s = s.previousElementSibling; }}
      let hasNext = false, n = cur.nextElementSibling;
      while (n) {{ if (n.tagName === cur.tagName) {{ hasNext = true; break; }} n = n.nextElementSibling; }}
      parts.unshift(idx > 1 || hasNext ? `${{tag}}[${{idx}}]` : tag);
      cur = cur.parentElement;
    }}
    return "/" + parts.join("/");
  }}

  function toAbs(raw) {{
    if (!raw) return "";
    try {{ return new URL(raw, location.href).href; }} catch (_e) {{ return String(raw); }}
  }}

  function isUsableMediaUrl(u) {{
    return Boolean(u && !u.startsWith("blob:") && !u.startsWith("data:image/svg+xml"));
  }}

  function extractMedia(el) {{
    const found = new Set();
    const inspect = (n) => {{
      if (!n || n.nodeType !== 1) return;
      const t = n.tagName.toLowerCase();
      if (t === "img") {{
        const src = n.currentSrc || n.getAttribute("src") || n.dataset?.src;
        if (isUsableMediaUrl(src)) found.add(toAbs(src));
      }} else if (t === "video" || t === "audio") {{
        const src = n.currentSrc || n.getAttribute("src");
        if (isUsableMediaUrl(src)) found.add(toAbs(src));
        n.querySelectorAll("source[src]").forEach((s) => {{
          const u = s.getAttribute("src");
          if (isUsableMediaUrl(u)) found.add(toAbs(u));
        }});
        const poster = n.getAttribute("poster");
        if (isUsableMediaUrl(poster)) found.add(toAbs(poster));
      }} else if (t === "a") {{
        const h = n.getAttribute("href") || "";
        if (/\\.(png|jpe?g|gif|webp|svg|mp4|webm|mov|m3u8|mp3|wav|flac|pdf)(\\?|$)/i.test(h)) found.add(toAbs(h));
      }}
    }};
    inspect(el);
    if (!found.size && el.querySelectorAll) {{
      const kids = el.querySelectorAll("img, video, audio");
      if (kids.length > 0 && kids.length <= 3) kids.forEach(inspect);
    }}
    return Array.from(found).slice(0, 5);
  }}

  function formatOutput({{ kind, url, title, selector, xpath, mediaUrls, text, linkUrl }}) {{
    const lines = [`[${{kind}}]`, `URL: ${{url}}`];
    if (title) lines.push(`Title: ${{title}}`);
    if (selector) lines.push(`Selector: ${{selector}}`);
    if (xpath) lines.push(`XPath: ${{xpath}}`);
    if (linkUrl && linkUrl !== url) lines.push(`Link: ${{linkUrl}}`);
    if (mediaUrls && mediaUrls.length) mediaUrls.forEach((m) => lines.push(`Media: ${{m}}`));
    if (text) lines.push(`Text: ${{text}}`);
    return lines.join("\\n");
  }}

  function updateOverlay(el) {{
    ensureUI();
    if (!el || el.nodeType !== 1) {{
      overlayBox.style.display = "none"; labelBox.style.display = "none"; return;
    }}
    const r = el.getBoundingClientRect();
    overlayBox.style.display = "block";
    overlayBox.style.left = `${{r.left}}px`; overlayBox.style.top = `${{r.top}}px`;
    overlayBox.style.width = `${{Math.max(r.width, 2)}}px`; overlayBox.style.height = `${{Math.max(r.height, 2)}}px`;
    const tag = el.tagName.toLowerCase();
    const badge = tag === "img" ? "Image" : tag === "video" ? "Video" : tag === "audio" ? "Audio" : tag === "a" ? "Link" : "Element";
    const idPart = el.id ? `#${{el.id}}` : "";
    const cls = stableClasses(el).map((c) => `.${{c}}`).join("");
    labelBox.innerHTML = "";
    const b = document.createElement("span"); b.className = "ap-badge"; b.textContent = badge;
    const d = document.createElement("span"); d.textContent = `${{tag}}${{idPart}}${{cls}} (${{Math.round(r.width)}}×${{Math.round(r.height)}})`;
    const h = document.createElement("span"); h.className = "ap-hint"; h.textContent = "点击复制 · ↑↓调层级 · Esc退出";
    labelBox.append(b, d, h);
    labelBox.style.display = "block";
    const top = r.top >= 34 ? r.top - 30 : Math.min(window.innerHeight - 32, r.bottom + 6);
    const left = Math.max(8, Math.min(r.left, window.innerWidth - 360));
    labelBox.style.top = `${{Math.max(6, top)}}px`; labelBox.style.left = `${{left}}px`;
  }}

  function elAt(x, y) {{
    let el = document.elementFromPoint(x, y);
    if (!el || el.id === HOST_ID) return null;
    // Pierce open Shadow DOM trees (Web Components)
    let depth = 0;
    while (el && el.shadowRoot && depth < 8) {{
      const inner = el.shadowRoot.elementFromPoint(x, y);
      if (!inner || inner === el) break;
      el = inner;
      depth++;
    }}
    return el;
  }}

  async function captureElement(el) {{
    const selector = buildSelector(el);
    const xpath = buildXPath(el);
    const mediaUrls = extractMedia(el);
    const text = cleanText(el.innerText || el.textContent || el.getAttribute("alt") || "", 260);
    const anchorUrl = text ? buildFragUrl(location.href, text) : location.href;
    const linkHref = el.tagName.toLowerCase() === "a" ? toAbs(el.getAttribute("href")) : "";
    const isMedia = mediaUrls.length > 0 && ["img", "video", "audio"].includes(el.tagName.toLowerCase());
    const output = formatOutput({{
      kind: isMedia ? "Web Media Path" : "Web Element Path",
      url: anchorUrl,
      title: cleanText(document.title, 120),
      selector, xpath, mediaUrls, text, linkUrl: linkHref
    }});
    await deliverPayload(
      {{ text: output, source: isMedia ? "web-media" : "web-element", label: isMedia ? mediaUrls[0] : (document.title || location.hostname) }},
      isMedia ? "已复制媒体路径" : "已复制元素路径",
      selector || anchorUrl
    );
  }}

  async function captureSelection(sel) {{
    const selectedText = sel.toString().trim();
    if (!selectedText) return false;
    const container = sel.anchorNode && sel.anchorNode.nodeType === 1 ? sel.anchorNode : (sel.anchorNode?.parentElement || document.body);
    const anchorUrl = buildFragUrl(location.href, selectedText);
    const output = formatOutput({{
      kind: "Web Highlight Path",
      url: anchorUrl,
      title: cleanText(document.title, 120),
      selector: buildSelector(container),
      xpath: buildXPath(container),
      mediaUrls: [],
      text: cleanText(selectedText, 400)
    }});
    await deliverPayload(
      {{ text: output, source: "web-selection", label: cleanText(selectedText, 60) }},
      "已复制文字定位",
      anchorUrl
    );
    return true;
  }}

  async function capturePage() {{
    const output = formatOutput({{ kind: "Web Page", url: location.href, title: cleanText(document.title, 120) }});
    await deliverPayload(
      {{ text: output, source: "web-page", label: document.title || location.hostname }},
      "已复制页面路径",
      location.href
    );
  }}

  function onMove(e) {{
    if (!pickerActive) return;
    const el = elAt(e.clientX, e.clientY);
    if (el && el !== hoveredEl) {{ hoveredEl = el; navStack = [el]; updateOverlay(el); }}
  }}
  function onClick(e) {{
    if (!pickerActive) return;
    e.preventDefault(); e.stopPropagation(); e.stopImmediatePropagation();
    const t = hoveredEl || elAt(e.clientX, e.clientY);
    stopPicker();
    if (t) captureElement(t);
  }}
  function onCtx(e) {{
    if (!pickerActive) return;
    e.preventDefault(); e.stopPropagation();
    stopPicker();
    showToast("AnyPath", "已取消");
  }}
  function onKey(e) {{
    if (!pickerActive) return;
    if (e.key === "Escape") {{ e.preventDefault(); e.stopPropagation(); stopPicker(); showToast("AnyPath", "已取消"); return; }}
    if (e.key === "Enter" && hoveredEl) {{ e.preventDefault(); e.stopPropagation(); const t = hoveredEl; stopPicker(); captureElement(t); return; }}
    if ((e.key === "ArrowUp" || e.key === "w" || e.key === "W") && hoveredEl) {{
      e.preventDefault(); e.stopPropagation();
      const p = hoveredEl.parentElement;
      if (p && p !== document.documentElement) {{ hoveredEl = p; navStack.push(p); updateOverlay(hoveredEl); }}
      return;
    }}
    if ((e.key === "ArrowDown" || e.key === "s" || e.key === "S") && navStack.length > 1) {{
      e.preventDefault(); e.stopPropagation();
      navStack.pop(); hoveredEl = navStack[navStack.length - 1]; updateOverlay(hoveredEl);
    }}
  }}

  function startPicker() {{
    ensureUI();
    pickerActive = true; hoveredEl = null; navStack = [];
    document.documentElement.style.cursor = "crosshair";
    window.addEventListener("mousemove", onMove, true);
    window.addEventListener("click", onClick, true);
    window.addEventListener("contextmenu", onCtx, true);
    window.addEventListener("keydown", onKey, true);
    showToast("点选页面元素", `点击复制，↑↓ 切换层级，再按 ${{activeCfg.hotkeyLabel}} 复制整页，Esc 退出`);
  }}
  function stopPicker() {{
    pickerActive = false; hoveredEl = null; navStack = [];
    document.documentElement.style.cursor = "";
    window.removeEventListener("mousemove", onMove, true);
    window.removeEventListener("click", onClick, true);
    window.removeEventListener("contextmenu", onCtx, true);
    window.removeEventListener("keydown", onKey, true);
    if (overlayBox) overlayBox.style.display = "none";
    if (labelBox) labelBox.style.display = "none";
  }}

  window.__ANYPATH_DESKTOP_API__ = {{
    trigger(cfg) {{
      if (cfg) activeCfg = cfg;
      if (pickerActive) {{ stopPicker(); capturePage(); return; }}
      const sel = window.getSelection();
      if (sel && sel.toString().trim().length > 0) {{ captureSelection(sel); return; }}
      startPicker();
    }}
  }};

  window.__ANYPATH_DESKTOP_API__.trigger(CFG);
  return "ok";
}})();
"""


def _run_osascript(script: str, args: list[str] | None = None, timeout: float = 3.0) -> tuple[int, str, str]:
    cmd = ["osascript", "-e", script]
    if args:
        cmd.extend(args)
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return (proc.returncode, proc.stdout.strip(), proc.stderr.strip())
    except Exception as err:
        return (1, "", str(err))


def _get_active_tab_meta(app_name: str, engine: str) -> tuple[str, str]:
    """Read (url, title) of the browser's active tab (does NOT require Apple Events JS)."""
    if engine == "safari":
        script = f"""
        tell application "{app_name}"
            if (count of windows) > 0 then
                set t to current tab of front window
                return (URL of t) & linefeed & (name of t)
            end if
        end tell
        """
    else:
        script = f"""
        tell application "{app_name}"
            if (count of windows) > 0 then
                set t to active tab of front window
                return (URL of t) & linefeed & (title of t)
            end if
        end tell
        """
    rc, out, _ = _run_osascript(script, timeout=2.0)
    if rc != 0 or not out:
        return ("", "")
    lines = out.splitlines()
    url = lines[0].strip() if lines else ""
    title = lines[1].strip() if len(lines) > 1 else ""
    return (url, title)


def _execute_browser_js(app_name: str, engine: str, js_code: str) -> tuple[bool, str]:
    """Execute JS in the active tab via AppleScript. Returns (ok, stderr)."""
    if engine == "safari":
        script = f"""
        on run argv
            set jsCode to item 1 of argv
            tell application "{app_name}"
                if (count of windows) > 0 then
                    do JavaScript jsCode in current tab of front window
                end if
            end tell
        end run
        """
    else:
        script = f"""
        on run argv
            set jsCode to item 1 of argv
            tell application "{app_name}"
                if (count of windows) > 0 then
                    execute active tab of front window javascript jsCode
                end if
            end tell
        end run
        """
    rc, _out, err = _run_osascript(script, args=[js_code], timeout=3.0)
    return (rc == 0, err)


def _is_js_disabled_error(stderr: str) -> bool:
    low = stderr.lower()
    return (
        "javascript through applescript is turned off" in low
        or "allow javascript from apple events" in low
        or "通过 applescript 执行 javascript 的功能已关闭" in low
        or "允许 apple 事件中的 javascript" in low
        or "允许来自 apple 事件的 javascript" in low
        or ("javascript" in low and "applescript" in low)
    )


def trigger_browser_capture(
    bundle_id: str,
    pid: int,
    bridge_url: str,
    hotkey_label: str,
) -> BrowserCaptureOutcome:
    """Capture from the active browser without needing any browser extension.

    1. Attempts AppleScript JS injection (enables full element picker, Selector/XPath, media).
    2. If "Allow JavaScript from Apple Events" is off or the tab is restricted (e.g. chrome://),
       gracefully falls back to URL + Title (via AppleScript or AXDocument) + Cmd+C selection
       highlight + AX surrounding context.
    """
    entry = SUPPORTED_BROWSERS.get(bundle_id)
    if entry is None:
        return BrowserCaptureOutcome(status="unsupported")

    app_name, engine = entry
    url, title = _get_active_tab_meta(app_name, engine)
    if not url and pid > 0:
        ax_doc, ax_title = get_active_window_attrs(pid)
        if ax_doc and ax_doc.startswith(("http://", "https://")):
            url = ax_doc
            title = title or ax_title

    # Restricted internal browser pages cannot execute JS
    restricted_page = url.startswith(
        ("chrome://", "edge://", "arc://", "brave://", "about:", "chrome-extension://")
    )

    needs_js_perm = False
    if not restricted_page:
        js_code = build_injected_js(bridge_url=bridge_url, hotkey_label=hotkey_label)
        ok, err = _execute_browser_js(app_name, engine, js_code)
        if ok:
            return BrowserCaptureOutcome(
                status="injected",
                browser_name=app_name,
            )
        needs_js_perm = _is_js_disabled_error(err)

    # Graceful fallback (Scheme A): URL + Title + optional selected text highlight + AX context
    if not url:
        return BrowserCaptureOutcome(
            status="error",
            browser_name=app_name,
            needs_js_permission=needs_js_perm,
            error_message="无法读取当前标签页链接",
        )

    copied = simulate_cmd_c_and_wait()
    selected_text = get_clipboard_plain_text().strip() if copied else ""
    if selected_text.startswith(CLIPBOARD_MAGIC_PREFIX):
        selected_text = ""

    final_url = build_text_fragment_url(url, selected_text) if selected_text else url
    surrounding = (
        extract_ax_surrounding_context(pid, selected_text)
        if selected_text and pid > 0
        else []
    )

    kind = "Web Highlight Path" if selected_text else "Web Page"
    source = "web-selection" if selected_text else "web-page"
    lines = [f"[{kind}]", f"URL: {final_url}"]
    if title:
        lines.append(f"Title: {title}")
    if selected_text:
        lines.append(f"Text: {selected_text}")
    if surrounding:
        lines.append("\n## Surrounding Context")
        for s in surrounding:
            lines.append(f"- {s}")

    saved = save_web_capture("\n".join(lines), label=title or os.path.basename(url) or "page")
    return BrowserCaptureOutcome(
        status="fallback_captured",
        saved_path=str(saved),
        label=title or final_url,
        source=source,
        needs_js_permission=needs_js_perm,
        browser_name=app_name,
    )
