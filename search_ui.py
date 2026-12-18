"""SSBM Archive Search (beta) — Catalog + full text + year scope + phonetic Telugu."""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from flask import Flask, request

from db_manager import SSBMDatabase

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

_ROOT = Path(__file__).resolve().parent
app = Flask(__name__, static_folder=str(_ROOT / "static"), static_url_path="/static")
DB_PATH = "ssbm_archive.db"

# Tiny offline fallback when Google Input Tools is unreachable (demo safety net).
_LOCAL_TE = {
    "sai": "సాయి",
    "saayi": "సాయి",
    "swami": "స్వామి",
    "swamy": "స్వామి",
    "prema": "ప్రేమ",
    "guru": "గురు",
    "katha": "కథ",
    "kadha": "కథ",
    "balavikas": "బాలవికాస్",
    "balavikaas": "బాలవికాస్",
    "editor": "ఎడిటర్",
    "sathyam": "సత్యం",
    "satyam": "సత్యం",
    "dharmam": "ధర్మం",
    "shanthi": "శాంతి",
    "shanti": "శాంతి",
    "matha": "మాట",
    "maata": "మాట",
    "sayimaata": "సాయిమాట",
    "sayimata": "సాయిమాట",
}

PAGE = """<!doctype html>
<html lang="te">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1"/>
  <title>ఆర్కైవ్ శోధన · సత్యసాయి బాలవికాస్ (beta)</title>
  <link rel="icon" href="/static/favicon.png"/>
  <link rel="preconnect" href="https://fonts.googleapis.com"/>
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin/>
  <link href="https://fonts.googleapis.com/css2?family=Noto+Sans+Telugu:wght@400;500;600&family=Noto+Serif+Telugu:wght@400;600&family=Ramabhadra&family=Source+Sans+3:wght@400;600&display=swap" rel="stylesheet"/>
  <style>
    :root {
      --paper: #f4efe4;
      --paper-raised: #fbf7ee;
      --ink: #1c1917;
      --ink-muted: #5e564e;
      --rule: #d7c9b4;
      --accent: #8b3a2a;
      --accent-soft: #c45c26;
      --cover-shadow: 0 10px 28px rgb(28 25 23 / 12%);
      --font-display: "Ramabhadra", "Noto Serif Telugu", serif;
      --font-ui: "Noto Sans Telugu", "Source Sans 3", sans-serif;
      --site-width: min(960px, calc(100% - 2rem));
      --silk-url: url("/static/brand/silk-texture.jpg");
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      min-height: 100vh;
      font-family: var(--font-ui);
      color: var(--ink);
      line-height: 1.55;
      background-color: #c5c0b6;
      background-image: var(--silk-url);
      background-attachment: fixed;
      background-size: cover;
      background-position: center;
    }
    .shell {
      min-height: 100vh;
      position: relative;
      display: flex;
      flex-direction: column;
    }
    .shell::before {
      content: "";
      position: fixed;
      inset: 0;
      z-index: 0;
      pointer-events: none;
      background: rgb(255 255 255 / 6%);
    }
    .masthead, main, footer {
      position: relative;
      z-index: 1;
      width: var(--site-width);
      margin-left: auto;
      margin-right: auto;
    }
    .masthead {
      margin-top: 0.85rem;
      background: color-mix(in srgb, var(--paper) 82%, transparent);
      backdrop-filter: blur(14px);
      -webkit-backdrop-filter: blur(14px);
      border: 1px solid color-mix(in srgb, var(--rule) 70%, transparent);
      border-radius: 16px;
      box-shadow: var(--cover-shadow);
      overflow: hidden;
    }
    .brand-row {
      display: grid;
      grid-template-columns: 64px 1fr 64px;
      gap: 0.75rem;
      align-items: center;
      padding: 0.85rem 1rem 0.65rem;
    }
    .brand-logo {
      width: 64px;
      height: 64px;
      object-fit: contain;
      border-radius: 50%;
      padding: 4px;
      background: var(--paper-raised);
      border: 1px solid var(--rule);
    }
    .brand-titles { text-align: center; min-width: 0; }
    .brand-titles h1 {
      margin: 0;
      font-family: var(--font-display);
      font-weight: 400;
      font-size: clamp(1.25rem, 4vw, 1.95rem);
      line-height: 1.25;
      letter-spacing: 0.01em;
    }
    .brand-titles .sub {
      margin: 0.2rem 0 0;
      color: var(--ink-muted);
      font-size: 0.92rem;
    }
    .brand-titles .product {
      margin: 0.45rem 0 0;
      display: inline-flex;
      align-items: center;
      gap: 0.45rem;
      font-size: 0.95rem;
      color: var(--accent);
      font-weight: 600;
    }
    .beta {
      display: inline-block;
      font-size: 0.68rem;
      font-weight: 600;
      letter-spacing: 0.06em;
      text-transform: uppercase;
      padding: 0.18rem 0.45rem;
      border-radius: 999px;
      background: color-mix(in srgb, var(--accent) 12%, var(--paper-raised));
      color: var(--accent);
      border: 1px solid color-mix(in srgb, var(--accent) 28%, var(--rule));
    }
    .toolbar {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 0.75rem;
      flex-wrap: wrap;
      padding: 0.45rem 1rem 0.7rem;
      border-top: 1px solid color-mix(in srgb, var(--rule) 70%, transparent);
      color: var(--ink-muted);
      font-size: 0.88rem;
    }
    .toolbar a { color: var(--accent); text-decoration: none; }
    .toolbar a:hover { text-decoration: underline; }
    main { padding: 1rem 0 2.5rem; flex: 1; }
    .panel {
      background: color-mix(in srgb, var(--paper-raised) 92%, transparent);
      border: 1px solid var(--rule);
      border-radius: 16px;
      box-shadow: var(--cover-shadow);
      padding: 1rem 1.1rem 1.15rem;
    }
    .tabs { display: flex; gap: 8px; margin-bottom: 12px; flex-wrap: wrap; }
    .tabs a {
      padding: 8px 14px; border-radius: 999px; text-decoration: none;
      border: 1px solid var(--rule); color: var(--ink); background: var(--paper-raised);
    }
    .tabs a.active {
      background: var(--accent); color: #fffdf8; border-color: var(--accent);
    }
    form.search {
      display: grid; gap: 10px; grid-template-columns: 1fr 1fr;
    }
    form.search .full { grid-column: 1 / -1; }
    label { display: block; font-size: 0.8rem; color: var(--ink-muted); margin-bottom: 4px; }
    input[type=text], input[type=number], select {
      width: 100%; padding: 10px 12px; border: 1px solid var(--rule);
      border-radius: 8px; font: inherit; font-size: 1.05rem; background: #fff;
      color: var(--ink);
    }
    .qwrap { position: relative; }
    .suggest {
      display: none; position: absolute; left: 0; right: 0; top: calc(100% + 4px);
      z-index: 40; background: #fff; border: 1px solid var(--rule);
      border-radius: 10px; box-shadow: var(--cover-shadow);
      max-height: 280px; overflow: auto; padding: 4px;
    }
    .suggest.open { display: block; }
    .suggest button {
      display: flex; width: 100%; align-items: center; gap: 10px;
      background: transparent; color: var(--ink); border: 0; border-radius: 8px;
      padding: 8px 10px; text-align: left; cursor: pointer; font: inherit;
    }
    .suggest button:hover, .suggest button.active {
      background: color-mix(in srgb, var(--accent) 10%, #fff);
    }
    .suggest .num {
      flex: 0 0 1.4rem; width: 1.4rem; height: 1.4rem; border-radius: 999px;
      background: color-mix(in srgb, var(--accent) 12%, var(--paper));
      color: var(--accent); font-size: 0.75rem;
      display: inline-flex; align-items: center; justify-content: center;
    }
    .suggest .word { flex: 1; font-size: 1.05rem; }
    .suggest .tag { color: var(--ink-muted); font-size: 0.78rem; }
    .hint { margin: 6px 0 0; color: var(--ink-muted); font-size: 0.82rem; }
    kbd {
      font-family: inherit; font-size: 0.78rem;
      border: 1px solid var(--rule); border-bottom-width: 2px;
      border-radius: 4px; padding: 0 0.28rem; background: var(--paper);
    }
    .actions { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
    button[type=submit], .actions button {
      background: var(--accent); color: #fffdf8; border: 0; border-radius: 8px;
      padding: 10px 16px; font: inherit; cursor: pointer;
    }
    button[type=submit]:hover { background: var(--accent-soft); }
    a.secondary {
      padding: 10px 16px; border-radius: 8px; text-decoration: none;
      border: 1px solid var(--accent); color: var(--accent); display: inline-block;
      background: transparent;
    }
    .check { display: flex; align-items: center; gap: 8px; font-size: 0.95rem; }
    .meta { color: var(--ink-muted); font-size: 0.9rem; margin: 16px 0 8px; }
    .hit {
      background: var(--paper-raised); border: 1px solid var(--rule);
      border-radius: 12px; padding: 14px 16px; margin: 10px 0;
      box-shadow: 0 4px 14px rgb(28 25 23 / 6%);
    }
    .hit h2 {
      margin: 0 0 6px; font-size: 1.15rem;
      font-family: var(--font-display); font-weight: 400;
    }
    .hit .row { color: var(--ink-muted); font-size: 0.9rem; margin-bottom: 8px; }
    .kind {
      display: inline-block; font-size: 0.75rem; padding: 2px 8px;
      border-radius: 999px;
      background: color-mix(in srgb, var(--accent) 12%, var(--paper));
      color: var(--accent); margin-right: 6px;
      font-family: var(--font-ui);
    }
    .snippet { font-size: 1.02rem; white-space: pre-wrap; word-break: break-word; }
    .snippet b { color: var(--accent-soft); }
    details { margin-top: 8px; }
    details summary { cursor: pointer; color: var(--accent); }
    .body {
      margin-top: 8px; padding: 10px; background: #fff; border-radius: 8px;
      border: 1px dashed var(--rule); white-space: pre-wrap; max-height: 320px;
      overflow: auto; font-size: 0.98rem;
    }
    .empty {
      padding: 24px; color: var(--ink-muted);
      background: color-mix(in srgb, var(--paper-raised) 90%, transparent);
      border: 1px dashed var(--rule); border-radius: 12px; margin-top: 12px;
    }
    footer {
      padding: 0.5rem 0 1.4rem;
      color: var(--ink-muted);
      font-size: 0.82rem;
      text-align: center;
    }
    @media (max-width: 700px) {
      form.search { grid-template-columns: 1fr; }
      .brand-row { grid-template-columns: 52px 1fr 52px; }
      .brand-logo { width: 52px; height: 52px; }
    }
  </style>
</head>
<body>
  <div class="shell">
    <header class="masthead">
      <div class="brand-row">
        <img class="brand-logo" src="/static/brand/logo.png" alt="సత్యసాయి బాలవికాస్"/>
        <div class="brand-titles">
          <h1>సత్యసాయి బాలవికాస్</h1>
          <p class="sub">తెలుగు మాసపత్రిక · Sathya Sai Balavikas</p>
          <p class="product">ఆర్కైవ్ శోధన <span class="beta">beta</span></p>
        </div>
        <img class="brand-logo" src="/static/brand/sssb-logo.jpg" alt="Sri Sathya Sai Baba"/>
      </div>
      <div class="toolbar">
        <span>Catalog · Full text · year scope · phonetic Telugu</span>
        <span>Archive search beta</span>
      </div>
    </header>
    <main>
      <div class="panel">
        <div class="tabs">
          <a class="__TAB_CAT__" href="?mode=catalog&q=__Q_RAW__&scope=__SCOPE_RAW__">Catalog</a>
          <a class="__TAB_FT__" href="?mode=fulltext&q=__Q_RAW__&scope=__SCOPE_RAW__">Full text</a>
        </div>
        <form class="search" method="get" action="/" id="search-form">
          <input type="hidden" name="mode" value="__MODE__"/>
          <div class="full">
            <label for="q">Query</label>
            <div class="qwrap">
              <input id="q" name="q" type="text" value="__Q__" placeholder="Type swami / prema / sai … or Telugu" autocomplete="off" autofocus/>
              <div id="suggest" class="suggest" role="listbox" aria-label="Phonetic suggestions"></div>
            </div>
            <p class="hint">Phonetic: type English letters → pick Telugu with <kbd>1</kbd>–<kbd>5</kbd>, <kbd>Tab</kbd>/<kbd>Enter</kbd>/<kbd>Space</kbd> (first), or keep “as typed”.</p>
          </div>
          <div>
            <label for="scope">Scope</label>
            <select id="scope" name="scope">
              __SCOPE_OPTIONS__
            </select>
          </div>
          <div>
            <label for="kind">Catalog kind</label>
            <select id="kind" name="kind">
              <option value="" __KIND_ALL__>All</option>
              <option value="heading" __KIND_H__>Heading</option>
              <option value="author" __KIND_A__>Author</option>
              <option value="series" __KIND_S__>Series</option>
            </select>
          </div>
          <div>
            <label for="limit">Limit</label>
            <input id="limit" name="limit" type="number" min="1" max="100" value="__LIMIT__"/>
          </div>
          <div class="full check">
            <input id="phonetic" type="checkbox" checked/>
            <label for="phonetic" style="margin:0">Phonetic Telugu (English keyboard)</label>
          </div>
          <div class="full check">
            <input id="exact" name="exact" type="checkbox" value="1" __EXACT__/>
            <label for="exact" style="margin:0">Exact word only</label>
          </div>
          <div class="full actions">
            <button type="submit">Search</button>
            <a class="secondary" href="/">Clear</a>
          </div>
        </form>
      </div>
      __RESULTS__
    </main>
    <footer>సత్యసాయి బాలవికాస్ archive search · beta</footer>
  </div>
  <script>
  (function () {
    const input = document.getElementById("q");
    const box = document.getElementById("suggest");
    const phonetic = document.getElementById("phonetic");
    const form = document.getElementById("search-form");
    let items = [];
    let active = 0;
    let timer = null;
    let seq = 0;

    function latinTokenAtCursor(value, caret) {
      const left = value.slice(0, caret);
      const m = left.match(/[A-Za-z]+$/);
      if (!m) return null;
      return { start: caret - m[0].length, end: caret, text: m[0] };
    }

    function hide() {
      box.classList.remove("open");
      box.innerHTML = "";
      items = [];
      active = 0;
    }

    function render() {
      if (!items.length) { hide(); return; }
      box.innerHTML = items.map((it, i) => {
        const tag = it.kind === "latin" ? "as typed" : (it.kind === "local" ? "offline" : "Telugu");
        return '<button type="button" role="option" data-i="' + i + '" class="' + (i === active ? "active" : "") + '">' +
          '<span class="num">' + (i + 1) + '</span>' +
          '<span class="word">' + it.label + '</span>' +
          '<span class="tag">' + tag + '</span></button>';
      }).join("");
      box.classList.add("open");
      box.querySelectorAll("button").forEach(btn => {
        btn.addEventListener("mousedown", (e) => {
          e.preventDefault();
          commit(Number(btn.dataset.i), false);
        });
      });
    }

    function commit(index, addSpace) {
      if (!items.length) return false;
      const it = items[Math.max(0, Math.min(items.length - 1, index))];
      const caret = input.selectionStart || input.value.length;
      const tok = latinTokenAtCursor(input.value, caret);
      if (!tok) { hide(); return false; }
      const before = input.value.slice(0, tok.start);
      const after = input.value.slice(tok.end);
      const insert = it.value + (addSpace ? " " : "");
      input.value = before + insert + after;
      const pos = before.length + insert.length;
      input.setSelectionRange(pos, pos);
      hide();
      input.focus();
      return true;
    }

    async function fetchSuggest(text) {
      const my = ++seq;
      try {
        const r = await fetch("/api/suggest?q=" + encodeURIComponent(text) + "&num=5");
        const data = await r.json();
        if (my !== seq) return;
        items = (data.suggestions || []).slice(0, 6);
        active = 0;
        render();
      } catch (e) {
        if (my !== seq) return;
        items = [{ value: text, label: text, kind: "latin" }];
        active = 0;
        render();
      }
    }

    function schedule() {
      if (!phonetic.checked) { hide(); return; }
      const caret = input.selectionStart || input.value.length;
      const tok = latinTokenAtCursor(input.value, caret);
      if (!tok || tok.text.length < 2) { hide(); return; }
      clearTimeout(timer);
      timer = setTimeout(() => fetchSuggest(tok.text), 160);
    }

    input.addEventListener("input", schedule);
    input.addEventListener("click", schedule);
    input.addEventListener("blur", () => setTimeout(hide, 150));

    input.addEventListener("keydown", (e) => {
      if (!box.classList.contains("open") || !items.length) return;
      if (e.key === "ArrowDown") {
        e.preventDefault();
        active = (active + 1) % items.length;
        render();
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        active = (active - 1 + items.length) % items.length;
        render();
      } else if (e.key === "Escape") {
        e.preventDefault();
        hide();
      } else if (e.key >= "1" && e.key <= "6" && Number(e.key) <= items.length) {
        e.preventDefault();
        commit(Number(e.key) - 1, true);
      } else if (e.key === "Tab") {
        e.preventDefault();
        commit(active, true);
      } else if (e.key === "Enter" && !e.shiftKey) {
        // Commit phonetic first; second Enter submits search.
        e.preventDefault();
        commit(active, false);
      } else if (e.key === " " ) {
        e.preventDefault();
        commit(active, true);
      }
    });

    form.addEventListener("submit", () => hide());
    phonetic.addEventListener("change", () => { if (!phonetic.checked) hide(); else schedule(); });
  })();
  </script>
</body>
</html>
"""


def _esc(s: str | None) -> str:
    return html.escape(s or "", quote=True)


def parse_scope(scope: str | None) -> tuple[int | None, int | None]:
    """Map UI scope to year_from/year_to. No schema change — filters publish_year."""
    if not scope:
        return None, None
    scope = scope.strip()
    if scope in ("", "all"):
        return None, None
    m = re.fullmatch(r"(\d{4})s", scope)
    if m:
        decade = int(m.group(1))
        return decade, decade + 9
    if re.fullmatch(r"\d{4}", scope):
        y = int(scope)
        return y, y
    return None, None


def _scope_options_html(selected: str, years: list[int]) -> str:
    opts = [("all", "All years")]
    decades = sorted({(y // 10) * 10 for y in years})
    for d in decades:
        opts.append((f"{d}s", f"{d}s ({d}–{d + 9})"))
    for y in years:
        opts.append((str(y), str(y)))
    parts = []
    for value, label in opts:
        sel = " selected" if value == (selected or "all") else ""
        parts.append(f'<option value="{_esc(value)}"{sel}>{_esc(label)}</option>')
    return "\n".join(parts)


def _fmt_catalog(results: list) -> str:
    if not results:
        return '<p class="empty">No catalog results.</p>'
    parts = [f'<p class="meta">{len(results)} catalog result(s)</p>']
    for r in results:
        y, m = r.get("publish_year"), r.get("publish_month")
        ed = r.get("edition_title") or r.get("edition_id") or ""
        if y:
            ed = f"{ed} ({y}-{m:02d})" if m else f"{ed} ({y})"
        parts.append(
            f"""
            <article class="hit">
              <h2><span class="kind">{_esc(r.get('kind'))}</span>{_esc(r.get('text'))}</h2>
              <div class="row">{_esc(ed)} · page {r.get('page')} · article: {_esc(r.get('article_title') or r.get('article_id'))}</div>
            </article>
            """
        )
    return "\n".join(parts)


def _fmt_fulltext(results: list) -> str:
    if not results:
        return '<p class="empty">No full-text results.</p>'
    parts = [f'<p class="meta">{len(results)} full-text result(s)</p>']
    for r in results:
        y, m = r.get("publish_year"), r.get("publish_month")
        ed = r.get("edition_title") or r.get("edition_id") or ""
        if y:
            ed = f"{ed} ({y}-{m:02d})" if m else f"{ed} ({y})"
        authors = ", ".join(r.get("authors") or []) or "—"
        series = r.get("series") or "—"
        pages = f"{r.get('start_page')}-{r.get('end_page')}"
        snip = r.get("snippet") or ""
        safe_snip = _esc(snip).replace("&lt;b&gt;", "<b>").replace("&lt;/b&gt;", "</b>")
        body = _esc(r.get("body") or "")
        parts.append(
            f"""
            <article class="hit">
              <h2>{_esc(r.get('title'))}</h2>
              <div class="row">{_esc(ed)} · pages {pages} · authors: {_esc(authors)} · series: {_esc(series)}</div>
              <div class="snippet">{safe_snip}</div>
              <details>
                <summary>Full article text</summary>
                <div class="body">{body}</div>
              </details>
            </article>
            """
        )
    return "\n".join(parts)


def _google_te_suggestions(text: str, num: int = 5) -> list[str]:
    """Windows-style phonetic suggestions via Google Input Tools (needs network)."""
    q = urllib.parse.urlencode(
        {
            "text": text,
            "itc": "te-t-i0-und",
            "num": str(num),
            "cp": "0",
            "cs": "1",
            "ie": "utf-8",
            "oe": "utf-8",
            "app": "ssbm-search",
        }
    )
    url = f"https://inputtools.google.com/request?{q}"
    req = urllib.request.Request(url, headers={"User-Agent": "ssbm-search/1.0"})
    with urllib.request.urlopen(req, timeout=2.5) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if isinstance(data, list) and data and data[0] == "SUCCESS" and data[1]:
        cands = data[1][0][1]
        return [c for c in cands if isinstance(c, str) and c.strip()]
    return []


def build_suggestions(text: str, num: int = 5) -> list[dict]:
    """Telugu phonetic candidates + always keep Latin 'as typed'."""
    text = (text or "").strip()
    if not text or not re.fullmatch(r"[A-Za-z]+", text):
        return []
    out: list[dict] = []
    seen: set[str] = set()

    def add(value: str, kind: str):
        v = value.strip()
        if not v or v in seen:
            return
        seen.add(v)
        out.append({"value": v, "label": v, "kind": kind})

    try:
        for c in _google_te_suggestions(text, num=num):
            add(c, "te")
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError, OSError):
        key = text.lower()
        if key in _LOCAL_TE:
            add(_LOCAL_TE[key], "local")
        # prefix fallbacks
        for k, v in _LOCAL_TE.items():
            if k.startswith(key) or key.startswith(k):
                add(v, "local")

    add(text, "latin")
    return out[: max(2, num + 1)]


@app.route("/")
def search_page():
    q = (request.args.get("q") or "").strip()
    mode = (request.args.get("mode") or "catalog").strip()
    kind = (request.args.get("kind") or "").strip() or None
    scope = (request.args.get("scope") or "all").strip()
    exact = request.args.get("exact") == "1"
    try:
        limit = max(1, min(100, int(request.args.get("limit") or 20)))
    except ValueError:
        limit = 20

    year_from, year_to = parse_scope(scope)
    db = SSBMDatabase(DB_PATH)
    years = db.list_years()

    results_html = '<p class="empty">Enter a query and search.</p>'
    if q:
        if mode == "fulltext":
            results_html = _fmt_fulltext(
                db.search_articles(
                    query_str=q,
                    limit=limit,
                    exact=exact,
                    year_from=year_from,
                    year_to=year_to,
                )
            )
        else:
            results_html = _fmt_catalog(
                db.search_catalog(
                    q,
                    kind=kind,
                    exact=exact,
                    limit=limit,
                    year_from=year_from,
                    year_to=year_to,
                )
            )
    db.close()

    page = (
        PAGE.replace("__MODE__", _esc(mode))
        .replace("__Q__", _esc(q))
        .replace("__Q_RAW__", _esc(q))
        .replace("__SCOPE_RAW__", _esc(scope))
        .replace("__SCOPE_OPTIONS__", _scope_options_html(scope, years))
        .replace("__LIMIT__", str(limit))
        .replace("__RESULTS__", results_html)
        .replace("__TAB_CAT__", "active" if mode != "fulltext" else "")
        .replace("__TAB_FT__", "active" if mode == "fulltext" else "")
        .replace("__EXACT__", "checked" if exact else "")
        .replace("__KIND_ALL__", "selected" if not kind else "")
        .replace("__KIND_H__", "selected" if kind == "heading" else "")
        .replace("__KIND_A__", "selected" if kind == "author" else "")
        .replace("__KIND_S__", "selected" if kind == "series" else "")
    )
    return page


@app.get("/api/suggest")
def api_suggest():
    q = request.args.get("q") or ""
    try:
        num = max(1, min(8, int(request.args.get("num") or 5)))
    except ValueError:
        num = 5
    suggestions = build_suggestions(q, num=num)
    return app.response_class(
        json.dumps(
            {"q": q, "suggestions": suggestions, "source": "google+local"},
            ensure_ascii=False,
        ),
        mimetype="application/json; charset=utf-8",
    )


@app.get("/api/search")
def api_search():
    mode = request.args.get("mode") or "catalog"
    q = request.args.get("q") or ""
    scope = request.args.get("scope") or "all"
    year_from, year_to = parse_scope(scope)
    db = SSBMDatabase(DB_PATH)
    exact = request.args.get("exact") == "1"
    limit = int(request.args.get("limit") or 20)
    if mode == "fulltext":
        results = db.search_articles(
            query_str=q or None,
            limit=limit,
            exact=exact,
            year_from=year_from,
            year_to=year_to,
        )
    else:
        results = db.search_catalog(
            q,
            kind=request.args.get("kind"),
            exact=exact,
            limit=limit,
            year_from=year_from,
            year_to=year_to,
        )
    db.close()
    return app.response_class(
        json.dumps(results, ensure_ascii=False, indent=2),
        mimetype="application/json; charset=utf-8",
    )


def main():
    global DB_PATH
    parser = argparse.ArgumentParser(description="SSBM archive search UI (beta)")
    parser.add_argument("-d", "--database", default="ssbm_archive.db")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5056)
    args = parser.parse_args()
    DB_PATH = args.database
    print(f"Search UI: http://{args.host}:{args.port}/  (db={DB_PATH})")
    app.run(host=args.host, port=args.port, debug=False)


if __name__ == "__main__":
    main()
