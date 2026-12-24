import difflib
import glob
import hashlib
import json
import os
import sys
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from PIL import Image

from common import (
    ASSETS_DIR,
    DUPLICATE_CHOICES_PATH,
    load_duplicate_choices,
    load_metadata,
    save_duplicate_choices,
)


def compute_image_hash(image_path):
    """Returns (pixel_hash, width, height) for the normalized RGBA pixel data."""
    with Image.open(image_path) as img:
        rgba = img.convert("RGBA")
        width, height = rgba.size
        header = f"{width}x{height}:".encode("ascii")
        digest = hashlib.sha256(header + rgba.tobytes()).hexdigest()
        return digest, width, height


def compute_group_name_similarity(filenames):
    """Returns max pairwise filename stem similarity (0.0 - 1.0) within a group."""
    stems = [os.path.splitext(f)[0].lower() for f in filenames]
    best = 0.0
    for i in range(len(stems)):
        for j in range(i + 1, len(stems)):
            a, b = stems[i], stems[j]
            ratio = difflib.SequenceMatcher(None, a, b).ratio()
            if a in b or b in a:
                ratio = max(ratio, 0.85)
            if ratio > best:
                best = ratio
    return round(best, 3)


def scan_duplicate_groups():
    """
    Scans each mod folder in assets/ independently for visually identical PNGs
    in textures/mob_effect/.
    """
    if not os.path.exists(ASSETS_DIR):
        return []

    metadata = load_metadata()
    saved_data = load_duplicate_choices()
    decisions = saved_data.get("decisions", {})

    groups = []
    mod_folders = sorted(
        f for f in os.listdir(ASSETS_DIR)
        if os.path.isdir(os.path.join(ASSETS_DIR, f))
    )

    for mod_folder in mod_folders:
        effect_dir = os.path.join(ASSETS_DIR, mod_folder, "textures", "mob_effect")
        if not os.path.isdir(effect_dir):
            continue

        png_paths = sorted(glob.glob(os.path.join(effect_dir, "*.png")))
        if len(png_paths) < 2:
            continue

        by_hash = {}
        for path in png_paths:
            fname = os.path.basename(path)
            try:
                img_hash, width, height = compute_image_hash(path)
            except Exception as e:
                print(f"[-] Could not read {mod_folder}/{fname}: {e}")
                continue
            by_hash.setdefault(img_hash, []).append({
                "name": fname,
                "width": width,
                "height": height,
                "size_bytes": os.path.getsize(path),
            })

        mod_info = metadata.get(mod_folder, {})
        mod_name = mod_info.get("name") or mod_folder
        mod_decisions = decisions.get(mod_folder, {})

        for img_hash, file_entries in by_hash.items():
            if len(file_entries) < 2:
                continue

            current_names = [f["name"] for f in file_entries]
            saved_entry = mod_decisions.get(img_hash)

            if saved_entry and set(saved_entry.get("files", [])) == set(current_names):
                status = "decided"
                keep = [f for f in saved_entry.get("keep", []) if f in current_names]
            elif saved_entry:
                status = "updated"
                keep = [f for f in saved_entry.get("keep", []) if f in current_names]
            else:
                status = "pending"
                keep = []

            similarity = compute_group_name_similarity(current_names)
            groups.append({
                "mod_folder": mod_folder,
                "mod_name": mod_name,
                "hash": img_hash,
                "status": status,
                "name_similarity": similarity,
                "files": file_entries,
                "keep": keep,
            })

    status_order = {"pending": 0, "updated": 1, "decided": 2}
    groups.sort(key=lambda g: (status_order.get(g["status"], 9), -g["name_similarity"], g["mod_folder"]))
    return groups


def get_excluded_icon_set():
    """
    Returns a set of (mod_folder, filename) tuples that should be excluded
    from the combined display grid based on duplicate_choices.json.
    """
    saved_data = load_duplicate_choices()
    decisions = saved_data.get("decisions", {})
    excluded = set()
    for mod_folder, mod_groups in decisions.items():
        if not isinstance(mod_groups, dict):
            continue
        for entry in mod_groups.values():
            for fname in entry.get("exclude", []):
                excluded.add((mod_folder, fname))
    return excluded


HTML_PAGE = """<!DOCTYPE html>
<html lang="tr">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Effect Icon Plus - Duplicate Icon Manager</title>
<style>
  :root {
    --bg: #181a1f;
    --surface: #21242b;
    --surface-2: #282c34;
    --border: #343944;
    --text: #e6edf3;
    --muted: #9aa4b2;
    --accent: #4f8cff;
    --green: #2ea043;
    --green-bg: rgba(46, 160, 67, 0.16);
    --red: #f85149;
    --red-bg: rgba(248, 81, 73, 0.12);
    --amber: #d29922;
    --amber-bg: rgba(210, 153, 34, 0.16);
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    background: var(--bg);
    color: var(--text);
  }
  header {
    position: sticky;
    top: 0;
    z-index: 20;
    background: rgba(24, 26, 31, 0.95);
    backdrop-filter: blur(8px);
    border-bottom: 1px solid var(--border);
    padding: 14px 24px;
    display: flex;
    flex-wrap: wrap;
    gap: 12px;
    align-items: center;
    justify-content: space-between;
  }
  .title-block h1 { margin: 0; font-size: 18px; }
  .title-block p { margin: 2px 0 0; font-size: 12px; color: var(--muted); }
  .stats {
    display: flex;
    gap: 10px;
    flex-wrap: wrap;
    font-size: 12px;
  }
  .stat-pill {
    background: var(--surface-2);
    border: 1px solid var(--border);
    padding: 5px 10px;
    border-radius: 999px;
  }
  .toolbar {
    padding: 14px 24px;
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    align-items: center;
    justify-content: space-between;
    border-bottom: 1px solid var(--border);
    background: var(--surface);
  }
  .tabs { display: flex; gap: 6px; flex-wrap: wrap; }
  button {
    cursor: pointer;
    border: 1px solid var(--border);
    background: var(--surface-2);
    color: var(--text);
    padding: 7px 12px;
    border-radius: 8px;
    font-size: 13px;
    transition: 0.15s ease;
  }
  button:hover { border-color: #555e70; }
  button.active { background: var(--accent); border-color: var(--accent); color: #fff; }
  button.primary { background: var(--green); border-color: var(--green); color: #fff; font-weight: 600; }
  button.primary:hover { filter: brightness(1.08); }
  button.danger-outline { color: #ff8b85; }
  input[type="search"] {
    background: var(--bg);
    border: 1px solid var(--border);
    color: var(--text);
    padding: 7px 12px;
    border-radius: 8px;
    font-size: 13px;
    min-width: 240px;
  }
  main {
    max-width: 1200px;
    margin: 20px auto 60px;
    padding: 0 20px;
    display: flex;
    flex-direction: column;
    gap: 16px;
  }
  .group-card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 16px;
  }
  .group-header {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 14px;
  }
  .mod-title { font-weight: 600; font-size: 15px; }
  .mod-folder { color: var(--muted); font-size: 12px; margin-left: 6px; font-family: monospace; }
  .badges { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
  .badge {
    font-size: 11px;
    padding: 3px 8px;
    border-radius: 999px;
    font-weight: 600;
    border: 1px solid transparent;
  }
  .badge.pending { background: var(--amber-bg); color: #f2cc60; border-color: rgba(210,153,34,0.4); }
  .badge.decided { background: var(--green-bg); color: #56d364; border-color: rgba(46,160,67,0.4); }
  .badge.updated { background: var(--red-bg); color: #ff8b85; border-color: rgba(248,81,73,0.4); }
  .badge.sim { background: rgba(79,140,255,0.15); color: #8ab4ff; border-color: rgba(79,140,255,0.35); }
  .icons-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(210px, 1fr));
    gap: 12px;
  }
  .icon-card {
    background: var(--surface-2);
    border: 2px solid var(--border);
    border-radius: 10px;
    padding: 12px;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 8px;
    cursor: pointer;
    transition: 0.15s ease;
    position: relative;
  }
  .icon-card:hover { border-color: #657085; }
  .icon-card.keep {
    border-color: var(--green);
    background: var(--green-bg);
  }
  .icon-card.exclude {
    border-color: rgba(248, 81, 73, 0.45);
    background: var(--red-bg);
    opacity: 0.72;
  }
  .checker-box {
    width: 84px;
    height: 84px;
    border-radius: 8px;
    border: 1px solid var(--border);
    display: flex;
    align-items: center;
    justify-content: center;
    background-image:
      linear-gradient(45deg, #26292f 25%, transparent 25%),
      linear-gradient(-45deg, #26292f 25%, transparent 25%),
      linear-gradient(45deg, transparent 75%, #26292f 75%),
      linear-gradient(-45deg, transparent 75%, #26292f 75%);
    background-size: 16px 16px;
    background-position: 0 0, 0 8px, 8px -8px, -8px 0;
    background-color: #2d3138;
  }
  .checker-box img {
    width: 64px;
    height: 64px;
    image-rendering: pixelated;
  }
  .fname {
    font-family: monospace;
    font-size: 12px;
    text-align: center;
    word-break: break-all;
  }
  .fmeta { font-size: 11px; color: var(--muted); }
  .state-tag {
    font-size: 11px;
    font-weight: 700;
    padding: 2px 8px;
    border-radius: 6px;
  }
  .keep .state-tag { background: var(--green); color: #fff; }
  .exclude .state-tag { background: var(--red); color: #fff; }
  .pending-tag { background: var(--border); color: var(--text); }
  .group-actions {
    margin-top: 12px;
    display: flex;
    gap: 8px;
    flex-wrap: wrap;
    justify-content: flex-end;
  }
  .empty {
    text-align: center;
    padding: 48px 20px;
    color: var(--muted);
    background: var(--surface);
    border: 1px dashed var(--border);
    border-radius: 12px;
  }
  #toast {
    position: fixed;
    bottom: 20px;
    right: 20px;
    background: #1f6feb;
    color: #fff;
    padding: 10px 16px;
    border-radius: 8px;
    font-size: 13px;
    font-weight: 600;
    opacity: 0;
    pointer-events: none;
    transition: opacity 0.2s ease;
    z-index: 50;
  }
  #toast.show { opacity: 1; }
</style>
</head>
<body>
<header>
  <div class="title-block">
    <h1>Effect Icon Plus - Duplicate Icon Manager</h1>
    <p>Ayni klasordeki gorsel olarak birebir ayni ikonlari secin. Secilmeyenler sadece birlestirilmis resimde gizlenir (assets silinmez).</p>
  </div>
  <div class="stats" id="statsBar"></div>
</header>

<div class="toolbar">
  <div class="tabs">
    <button id="tabPending" class="active" onclick="setFilter('pending')">Bekleyenler</button>
    <button id="tabAll" onclick="setFilter('all')">Tumu</button>
    <button id="tabDecided" onclick="setFilter('decided')">Karar Verilenler</button>
  </div>
  <div style="display:flex; gap:8px; flex-wrap:wrap; align-items:center;">
    <input type="search" id="searchBox" placeholder="Mod veya dosya adi ara..." oninput="render()">
    <button onclick="autoSelectPending()">Bekleyenlerde En Kisa Ismi Sec</button>
    <button class="primary" onclick="saveDecisions()">Kararlari Kaydet</button>
  </div>
</div>

<main id="content"></main>
<div id="toast"></div>

<script>
let groups = [];
let currentFilter = 'pending';

function showToast(msg) {
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.classList.add('show');
  setTimeout(() => el.classList.remove('show'), 2500);
}

async function loadGroups() {
  const res = await fetch('/api/groups');
  const data = await res.json();
  groups = data.groups || [];
  const pendingCount = groups.filter(g => g.status !== 'decided').length;
  if (pendingCount === 0 && groups.length > 0) {
    currentFilter = 'all';
    document.getElementById('tabPending').classList.remove('active');
    document.getElementById('tabAll').classList.add('active');
  }
  render();
}

function setFilter(f) {
  currentFilter = f;
  document.getElementById('tabPending').classList.toggle('active', f === 'pending');
  document.getElementById('tabAll').classList.toggle('active', f === 'all');
  document.getElementById('tabDecided').classList.toggle('active', f === 'decided');
  render();
}

function selectSingle(groupIdx, filename) {
  groups[groupIdx].keep = [filename];
  groups[groupIdx].status = 'decided';
  render();
}

function keepAll(groupIdx) {
  groups[groupIdx].keep = groups[groupIdx].files.map(f => f.name);
  groups[groupIdx].status = 'decided';
  render();
}

function resetGroup(groupIdx) {
  groups[groupIdx].keep = [];
  groups[groupIdx].status = 'pending';
  render();
}

function autoSelectPending() {
  let count = 0;
  for (const g of groups) {
    if (g.status !== 'decided' || g.keep.length === 0) {
      const sorted = [...g.files].sort((a, b) => a.name.length - b.name.length || a.name.localeCompare(b.name));
      g.keep = [sorted[0].name];
      g.status = 'decided';
      count++;
    }
  }
  render();
  showToast(count + ' bekleyen grup icin en kisa isim secildi (kaydetmeyi unutmayin).');
}

async function saveDecisions() {
  const decisions = {};
  for (const g of groups) {
    if (!g.keep || g.keep.length === 0) continue;
    const allNames = g.files.map(f => f.name);
    const keepSet = new Set(g.keep);
    const exclude = allNames.filter(n => !keepSet.has(n));
    if (!decisions[g.mod_folder]) decisions[g.mod_folder] = {};
    decisions[g.mod_folder][g.hash] = {
      files: allNames,
      keep: g.keep,
      exclude: exclude
    };
  }
  const res = await fetch('/api/save', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ decisions })
  });
  const out = await res.json();
  if (out.ok) {
    showToast('Kaydedildi! Toplam ' + out.excluded_count + ' ikon birlestirilmis gorselden haric tutulacak.');
  } else {
    showToast('Hata: ' + (out.error || 'Kaydedilemedi'));
  }
}

function render() {
  const q = document.getElementById('searchBox').value.trim().toLowerCase();
  const total = groups.length;
  const decided = groups.filter(g => g.status === 'decided' && g.keep.length > 0).length;
  const pending = total - decided;
  let excludedTotal = 0;
  for (const g of groups) {
    if (g.keep && g.keep.length > 0) {
      excludedTotal += (g.files.length - g.keep.length);
    }
  }

  document.getElementById('statsBar').innerHTML = `
    <span class="stat-pill">Toplam Grup: <b>${total}</b></span>
    <span class="stat-pill">Bekleyen: <b>${pending}</b></span>
    <span class="stat-pill">Karar Verilen: <b>${decided}</b></span>
    <span class="stat-pill">Haric Tutulan Ikon: <b>${excludedTotal}</b></span>
  `;

  const container = document.getElementById('content');
  const filtered = groups
    .map((g, idx) => ({ g, idx }))
    .filter(({ g }) => {
      if (currentFilter === 'pending' && g.status === 'decided' && g.keep.length > 0) return false;
      if (currentFilter === 'decided' && !(g.status === 'decided' && g.keep.length > 0)) return false;
      if (q) {
        const hay = (g.mod_name + ' ' + g.mod_folder + ' ' + g.files.map(f => f.name).join(' ')).toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

  if (filtered.length === 0) {
    container.innerHTML = `<div class="empty">${
      groups.length === 0
        ? 'Hicbir mod klasorunde birebir ayni (duplicate) ikon bulunamadi.'
        : 'Bu filtreye uygun grup bulunamadi.'
    }</div>`;
    return;
  }

  container.innerHTML = filtered.map(({ g, idx }) => {
    const hasChoice = g.keep && g.keep.length > 0;
    const statusBadge = g.status === 'updated'
      ? '<span class="badge updated">Guncellendi</span>'
      : (hasChoice ? '<span class="badge decided">Secildi</span>' : '<span class="badge pending">Bekliyor</span>');
    const simPct = Math.round(g.name_similarity * 100);
    const simBadge = `<span class="badge sim">Isim Benzerligi: %${simPct}</span>`;

    const cards = g.files.map(f => {
      const isKeep = hasChoice && g.keep.includes(f.name);
      const cls = hasChoice ? (isKeep ? 'keep' : 'exclude') : '';
      const tag = hasChoice
        ? (isKeep ? '<span class="state-tag">KALACAK</span>' : '<span class="state-tag">HARIC TUTULACAK</span>')
        : '<span class="state-tag pending-tag">SECMEK ICIN TIKLA</span>';
      const imgSrc = `/icon/${encodeURIComponent(g.mod_folder)}/${encodeURIComponent(f.name)}`;
      return `
        <div class="icon-card ${cls}" onclick="selectSingle(${idx}, '${f.name.replace(/'/g, "\\'")}')">
          <div class="checker-box"><img src="${imgSrc}" alt="${f.name}"></div>
          <div class="fname">${f.name}</div>
          <div class="fmeta">${f.width}x${f.height} px • ${f.size_bytes} B</div>
          ${tag}
        </div>
      `;
    }).join('');

    return `
      <section class="group-card">
        <div class="group-header">
          <div>
            <span class="mod-title">${g.mod_name}</span>
            <span class="mod-folder">(${g.mod_folder})</span>
          </div>
          <div class="badges">
            ${simBadge}
            ${statusBadge}
          </div>
        </div>
        <div class="icons-grid">${cards}</div>
        <div class="group-actions">
          <button onclick="keepAll(${idx})">Hepsini Tut (Duplicate Degil)</button>
          <button class="danger-outline" onclick="resetGroup(${idx})">Secimi Temizle</button>
        </div>
      </section>
    `;
  }).join('');
}

loadGroups();
</script>
</body>
</html>
"""


class DuplicateHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def _send_json(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/":
            body = HTML_PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if parsed.path == "/api/groups":
            groups = scan_duplicate_groups()
            self._send_json(200, {"groups": groups})
            return

        if parsed.path.startswith("/icon/"):
            parts = parsed.path[len("/icon/"):].split("/", 1)
            if len(parts) != 2:
                self.send_error(404)
                return
            mod_folder = os.path.basename(urllib.parse.unquote(parts[0]))
            filename = os.path.basename(urllib.parse.unquote(parts[1]))
            icon_path = os.path.join(ASSETS_DIR, mod_folder, "textures", "mob_effect", filename)
            if not os.path.isfile(icon_path):
                self.send_error(404)
                return
            with open(icon_path, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        self.send_error(404)

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/save":
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length)
            try:
                payload = json.loads(raw.decode("utf-8"))
                decisions = payload.get("decisions", {})
                if not isinstance(decisions, dict):
                    raise ValueError("Invalid decisions format")
                save_duplicate_choices({"decisions": decisions})
                excluded_count = sum(
                    len(entry.get("exclude", []))
                    for mod_groups in decisions.values()
                    if isinstance(mod_groups, dict)
                    for entry in mod_groups.values()
                )
                self._send_json(200, {"ok": True, "excluded_count": excluded_count, "path": DUPLICATE_CHOICES_PATH})
            except Exception as e:
                self._send_json(400, {"ok": False, "error": str(e)})
            return

        self.send_error(404)


def run_web_ui():
    groups = scan_duplicate_groups()
    pending = sum(1 for g in groups if g["status"] != "decided")
    print(f"[i] Found {len(groups)} duplicate icon group(s) across all mod folders ({pending} pending).")

    server = ThreadingHTTPServer(("127.0.0.1", 0), DuplicateHandler)
    port = server.server_address[1]
    url = f"http://127.0.0.1:{port}/"
    print(f"[>] Opening Duplicate Icon Manager at: {url}")
    print("[i] Press Ctrl+C in this terminal when you are done.")

    threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[>] Server stopped.")
    finally:
        server.server_close()


def main():
    if "--scan-only" in sys.argv:
        groups = scan_duplicate_groups()
        pending = sum(1 for g in groups if g["status"] != "decided")
        print(f"[i] Duplicate groups found: {len(groups)} ({pending} pending)")
        for g in groups:
            names = ", ".join(f["name"] for f in g["files"])
            print(f"  - [{g['status']}] {g['mod_folder']} (sim={g['name_similarity']}): {names}")
        return

    run_web_ui()


if __name__ == "__main__":
    main()
