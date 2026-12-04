#!/usr/bin/env python3
"""
Shorty D — Page Editor (Manage Me Integration)
----------------------------------------------
Manage your public link hub directly from Manage Me:
  1. Header Photo: the cinematic banner photo at the top of your page
  2. Latest Drop: artwork, title, subtitle, and 2 action buttons (Spotify, Apple, YouTube, etc.)
  3. Booking & Press Email
  4. Platforms shown in the center orbit (Spotify, Apple Music, YouTube, Instagram, TikTok)
  5. One-click Save & Publish straight to GitHub Pages.
"""

import http.server
import io
import json
import os
import re
import socketserver
import subprocess
import sys
import time
from datetime import datetime
import webbrowser
from html import escape, unescape
from pathlib import Path

try:
    from PIL import Image, ImageOps
    HAVE_PIL = True
except Exception:
    HAVE_PIL = False

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(HERE, "index.html")
ASSETS = os.path.join(HERE, "assets")
DROP_COVER_FILE = "assets/no-days-off-cover.jpg"
HEADER_PHOTO_FILE = "assets/header-photo.jpg"
PORT = 7440
LIVE_URL = "https://itsshortyd.github.io/shortyd-links/"
PUBLISH_FILES = ["index.html", DROP_COVER_FILE, HEADER_PHOTO_FILE, "assets/shortyd-logo.png"]
AUTO_FILE = os.path.join(HERE, "site_auto.json")   # local only, never published
LOGO_FILE = os.path.join(ASSETS, "topstars-logo.png")


# ---------------------------------------------------------------- helpers ----
def read_index():
    with open(INDEX, "r", encoding="utf-8") as f:
        return f.read()


def write_index(text):
    with open(INDEX, "w", encoding="utf-8") as f:
        f.write(text)


def bump_cache_version(asset_path):
    """
    Add/refresh a ?v=<timestamp> on every reference to this asset so the
    live site shows the new image immediately instead of a cached one.
    """
    html = read_index()
    stamp = str(int(time.time()))
    base = re.escape(asset_path)
    html = re.sub(base + r'(?:\?v=\d+)?', asset_path + "?v=" + stamp, html)
    write_index(html)


def save_image(raw_bytes, dest_filename):
    """Normalize an uploaded image to a clean JPEG at the fixed filename."""
    dest = os.path.join(HERE, dest_filename)
    if HAVE_PIL:
        try:
            img = Image.open(io.BytesIO(raw_bytes))
            img = ImageOps.exif_transpose(img)
            if img.mode in ("RGBA", "LA", "P"):
                img = img.convert("RGBA")
                bg = Image.new("RGB", img.size, (255, 255, 255))
                bg.paste(img, mask=img.split()[-1])
                img = bg
            img = img.convert("RGB")
            img.thumbnail((1600, 1600))
            img.save(dest, "JPEG", quality=88, optimize=True)
            return
        except Exception:
            pass
    with open(dest, "wb") as f:
        f.write(raw_bytes)


def parse_multipart(body, boundary):
    """Minimal multipart/form-data parser (fields + file uploads)."""
    parts = body.split(b"--" + boundary)
    fields, files = {}, {}
    for part in parts:
        if not part or part in (b"--\r\n", b"--", b"\r\n"):
            continue
        if b"\r\n\r\n" not in part:
            continue
        header_blob, data = part.split(b"\r\n\r\n", 1)
        data = data.rstrip(b"\r\n")
        headers = header_blob.decode("utf-8", "ignore")
        name_m = re.search(r'name="([^"]+)"', headers)
        if not name_m:
            continue
        name = name_m.group(1)
        if "filename=" in headers:
            fn = re.search(r'filename="([^"]*)"', headers).group(1)
            if fn and data:
                files[name] = data
        else:
            fields[name] = data.decode("utf-8", "ignore")
    return fields, files


def git_publish(message="Update site via Manage Me"):
    """Commit and push. Returns (ok, message)."""
    try:
        subprocess.run(["git", "-C", HERE, "add", "--"] + PUBLISH_FILES,
                       check=True, capture_output=True)
        staged = subprocess.run(
            ["git", "-C", HERE, "diff", "--cached", "--name-only", "--"] + PUBLISH_FILES,
            capture_output=True, text=True).stdout.strip()
        if not staged:
            return True, "No changes to publish — everything was already up to date."
        subprocess.run(
            ["git", "-C", HERE, "commit", "-m", message, "--"] + PUBLISH_FILES,
            check=True, capture_output=True)
        push = subprocess.run(["git", "-C", HERE, "push", "origin", "main"],
                              capture_output=True, text=True)
        if push.returncode != 0:
            return False, "Saved locally, but publish failed:\n" + push.stderr.strip()
        return True, "Published! Your live page will update in a minute or two."
    except subprocess.CalledProcessError as e:
        return False, "Git error:\n" + (e.stderr.decode() if e.stderr else str(e))


def extract_site_data():
    """Extract all editable settings from index.html."""
    html = read_index()
    data = {}

    # Drop Title & Subtitle
    m = re.search(r'id="dropTitle">(.*?)</h2>', html, re.S)
    data["drop_title"] = m.group(1).strip() if m else "NO DAYS OFF"

    m = re.search(r'id="dropSubtitle">(.*?)</p>', html, re.S)
    data["drop_subtitle"] = m.group(1).strip() if m else "Single • Available on all platforms"

    # Button 1
    m = re.search(r'id="dropBtn1Text">(.*?)</span>', html, re.S)
    data["btn1_text"] = m.group(1).strip() if m else "Spotify"

    m = re.search(r'id="dropBtn1"[^>]*href="([^"]+)"|href="([^"]+)"[^>]*id="dropBtn1"', html, re.S)
    data["btn1_url"] = (m.group(1) or m.group(2)).strip() if m else ""

    # Button 2
    m = re.search(r'id="dropBtn2Text">(.*?)</span>', html, re.S)
    data["btn2_text"] = m.group(1).strip() if m else "Apple Music"

    m = re.search(r'id="dropBtn2"[^>]*href="([^"]+)"|href="([^"]+)"[^>]*id="dropBtn2"', html, re.S)
    data["btn2_url"] = (m.group(1) or m.group(2)).strip() if m else ""

    # Booking Email
    m = re.search(r'id="bookingEmailText">(.*?)</span>', html, re.S)
    data["booking_email"] = m.group(1).strip() if m else "itsshortyd@gmail.com"

    # Orbit Platforms
    platforms = [
        ("spotify", "orbitSpotify"),
        ("applemusic", "orbitApple"),
        ("youtube", "orbitYouTube"),
        ("instagram", "orbitInstagram"),
        ("tiktok", "orbitTikTok")
    ]
    for key, pid in platforms:
        m = re.search(r'id="' + pid + r'"[^>]*href="([^"]+)"|href="([^"]+)"[^>]*id="' + pid + r'"', html, re.S)
        url = (m.group(1) or m.group(2)).strip() if m else ""
        
        # Check if hidden
        tag_m = re.search(r'<a[^>]*id="' + pid + r'"[^>]*>', html)
        is_shown = True
        if tag_m and "display:none" in tag_m.group(0):
            is_shown = False
            
        data[f"{key}_url"] = url
        data[f"{key}_show"] = is_shown

    for k, v in list(data.items()):
        if isinstance(v, str):
            data[k] = unescape(v)          # the form escapes again on the way out
    return data


def save_site_data(fields, files):
    """Save all form fields and uploaded artwork into index.html."""
    html = read_index()

    # Header Photo
    if "header_photo" in files and files["header_photo"]:
        save_image(files["header_photo"], HEADER_PHOTO_FILE)
        bump_cache_version(HEADER_PHOTO_FILE)
        html = read_index()

    # Drop Artwork
    if "drop_cover" in files and files["drop_cover"]:
        save_image(files["drop_cover"], DROP_COVER_FILE)
        bump_cache_version(DROP_COVER_FILE)
        html = read_index()

    # Drop Title
    title = fields.get("drop_title", "").strip()
    if title:
        is_next = re.search(r'id="dropTag">\s*NEXT DROP', html) is not None
        t_up = escape(title.upper())
        html = set_drop(html, title, label=('NEXT DROP — "' if is_next else 'NEWEST DROP — "') + t_up + '"')

    # Drop Subtitle
    sub = fields.get("drop_subtitle", "").strip()
    if sub:
        html = re.sub(r'(id="dropSubtitle">).*?(</p>)', r'\g<1>' + escape(sub) + r'\g<2>', html)

    # Button 1
    b1_text = fields.get("btn1_text", "").strip()
    b1_url = fields.get("btn1_url", "").strip()
    if b1_text:
        html = re.sub(r'(id="dropBtn1Text">).*?(</span>)', r'\g<1>' + escape(b1_text) + r'\g<2>', html)
    if b1_url:
        html = re.sub(r'(<a\s+[^>]*id="dropBtn1"[^>]*href=")[^"]*(")', r'\g<1>' + escape(b1_url) + r'\g<2>', html)
        html = re.sub(r'(<a\s+[^>]*href=")[^"]*("[^>]*id="dropBtn1")', r'\g<1>' + escape(b1_url) + r'\g<2>', html)

    # Button 2
    b2_text = fields.get("btn2_text", "").strip()
    b2_url = fields.get("btn2_url", "").strip()
    if b2_text:
        html = re.sub(r'(id="dropBtn2Text">).*?(</span>)', r'\g<1>' + escape(b2_text) + r'\g<2>', html)
    if b2_url:
        html = re.sub(r'(<a\s+[^>]*id="dropBtn2"[^>]*href=")[^"]*(")', r'\g<1>' + escape(b2_url) + r'\g<2>', html)
        html = re.sub(r'(<a\s+[^>]*href=")[^"]*("[^>]*id="dropBtn2")', r'\g<1>' + escape(b2_url) + r'\g<2>', html)

    # Booking Email
    email = fields.get("booking_email", "").strip()
    if email:
        safe_email = escape(email)
        html = re.sub(r'(id="bookingEmailText">).*?(</span>)', r'\g<1>' + safe_email + r'\g<2>', html)
        html = re.sub(r'(id="bookingLink"[^>]*href="mailto:)[^"]*(")', r'\g<1>' + safe_email + r'\g<2>', html)
        html = re.sub(r'(href="mailto:)[^"]*("[^>]*id="bookingLink")', r'\g<1>' + safe_email + r'\g<2>', html)

    # Orbit Platforms
    platforms = [
        ("spotify", "orbitSpotify"),
        ("applemusic", "orbitApple"),
        ("youtube", "orbitYouTube"),
        ("instagram", "orbitInstagram"),
        ("tiktok", "orbitTikTok")
    ]
    for key, pid in platforms:
        url = fields.get(f"{key}_url", "").strip()
        show = (f"{key}_show" in fields)
        if url:
            html = re.sub(r'(<a\s+[^>]*id="' + pid + r'"[^>]*href=")[^"]*(")', r'\g<1>' + escape(url) + r'\g<2>', html)
            html = re.sub(r'(<a\s+[^>]*href=")[^"]*("[^>]*id="' + pid + r'")', r'\g<1>' + escape(url) + r'\g<2>', html)

        def toggle_display(m):
            tag = m.group(0)
            if not show:
                if 'display:none' not in tag:
                    tag = re.sub(r'style="', 'style="display:none; ', tag)
            else:
                tag = re.sub(r'display:none;\s*', '', tag)
            return tag

        html = re.sub(r'<a\s+[^>]*id="' + pid + r'"[^>]*>', toggle_display, html)

    write_index(html)


# ------------------------------------------------- the Plan updates the site ----
def auto_state():
    try:
        with open(AUTO_FILE, "r", encoding="utf-8") as f:
            st = json.load(f)
        if isinstance(st, dict):
            st.setdefault("auto", True)
            return st
    except Exception:
        pass
    return {"auto": True}


def save_auto(st):
    tmp = AUTO_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)
    os.replace(tmp, AUTO_FILE)


def _put(html, pattern, value):
    """Swap the text between the two captured tags for a literal value."""
    return re.sub(pattern, lambda m: m.group(1) + value + m.group(2), html, flags=re.S)


def nice_date(iso):
    try:
        return datetime.strptime(iso, "%Y-%m-%d").strftime("%a, %b %-d")
    except Exception:
        return iso


def set_drop(html, title, label=None, tag=None, subtitle=None):
    t = escape(title)
    html = _put(html, r'(id="dropTitle">).*?(</h2>)', t)
    html = _put(html, r'(id="platformLabel">).*?(</p>)', label or 'NEWEST DROP — "' + t + '"')
    html = re.sub(r'(data-label="(?:SPOTIFY|APPLE MUSIC) &bull; STREAM )[^"]*(")',
                  lambda m: m.group(1) + escape(title.upper()) + m.group(2), html)
    if tag:
        html = _put(html, r'(id="dropTag">).*?(</span>)', escape(tag))
    if subtitle:
        html = _put(html, r'(id="dropSubtitle">).*?(</p>)', escape(subtitle))
    return html


def apply_plan_drop(p):
    """Called by the Plan when a release is next up or has gone out.
    p = {mode: next|latest, title, date (YYYY-MM-DD), kind?, cover_path?}"""
    st = auto_state()
    if not st.get("auto", True):
        return {"ok": True, "skipped": True, "message": "Automatic updates are off on the Site page."}
    title = (p.get("title") or "").strip()
    if not title:
        return {"ok": False, "message": "The Plan sent no title."}
    upcoming = p.get("mode") == "next"
    when = nice_date(p.get("date") or "")
    kind = (p.get("kind") or "Single").strip()
    t_up = escape(title.upper())
    if upcoming:
        tag, sub = "NEXT DROP", f"{kind} • Out {when}"
        short = nice_date(p.get("date") or "").split(", ")[-1]
        label = f'NEXT DROP — "{t_up}" · {escape(short.upper())}'
    else:
        tag, sub = "LATEST DROP", f"{kind} • Out now on all platforms"
        label = f'NEWEST DROP — "{t_up}"'

    before = extract_site_data().get("drop_title", "")
    html = set_drop(read_index(), title, label=label, tag=tag, subtitle=sub)
    write_index(html)

    cover = p.get("cover_path") or ""
    cover_note = ""
    if cover and os.path.isfile(cover):
        with open(cover, "rb") as f:
            save_image(f.read(), DROP_COVER_FILE)
        bump_cache_version(DROP_COVER_FILE)
    elif before.strip().lower() != title.lower() and os.path.isfile(LOGO_FILE):
        with open(LOGO_FILE, "rb") as f:            # never show the last song's art on a new song
            save_image(f.read(), DROP_COVER_FILE)
        bump_cache_version(DROP_COVER_FILE)
        cover_note = " No cover art found in the song's folder, so the Top Stars logo stands in."

    ok, msg = git_publish(f"Plan: {tag.title()} — {title}")
    st["last"] = {"at": datetime.now().strftime("%Y-%m-%d %H:%M"), "mode": "next" if upcoming else "latest",
                  "title": title, "date": p.get("date") or "", "ok": ok, "message": msg + cover_note}
    save_auto(st)
    return {"ok": ok, "message": msg + cover_note}


# ------------------------------------------------------------------- page ----
def editor_page():
    data = extract_site_data()
    st = auto_state()
    cb = int(time.time())
    last = st.get("last") or {}
    if last:
        what = "Next drop" if last.get("mode") == "next" else "Latest drop"
        when = ""
        try:
            when = datetime.strptime(last["at"], "%Y-%m-%d %H:%M").strftime("%b %-d, %-I:%M %p")
        except Exception:
            when = last.get("at", "")
        state = "ok" if last.get("ok") else "err"
        last_html = (f'<div class="auto-last {state}"><b>{escape(what)}: {escape(last.get("title",""))}</b>'
                     f'<span>{escape(when)} · {escape(last.get("message",""))}</span></div>')
    else:
        last_html = ('<div class="auto-last"><span>Nothing yet. When a release on the Plan is coming up, '
                     'the site shows it as the next drop. Once it is posted, it becomes the latest drop.</span></div>')

    def chk(v):
        return "checked" if v else ""

    plats = [("spotify", "Spotify"), ("applemusic", "Apple Music"), ("youtube", "YouTube"),
             ("instagram", "Instagram"), ("tiktok", "TikTok")]
    plat_rows = "".join(
        f'''<div class="link-row">
          <label class="switch"><input type="checkbox" name="{k}_show" {chk(data[k + "_show"])}><i></i></label>
          <span class="link-name">{n}</span>
          <input type="text" name="{k}_url" value="{escape(data[k + "_url"])}" placeholder="Link">
        </div>''' for k, n in plats)

    return f"""<!DOCTYPE html>
<html lang="en" class="mm" data-area="site"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Site · Manage Me</title>
<link rel="stylesheet" href="/ui/mm.css">
<script src="/ui/mm.js"></script>
<style>
  html.mm, html.mm body {{ background: #f4f4f6; color: #16171a; }}
  html.mm {{ --mm-text:#16171a; --mm-muted:#6b6f78; --mm-dim:#9a9ea6; --mm-accent:#1a9e5c; }}
  html.mm ::-webkit-scrollbar-thumb {{ background:#cfd1d6; border-color:#f4f4f6; }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: var(--mm-font); }}
  .wrap {{ max-width: 1180px; margin: 0 auto; padding: 22px 28px 48px; }}

  .top {{ display:flex; align-items:center; gap:16px; margin-bottom:20px; flex-wrap:wrap; }}
  .top h1 {{ font:800 26px/1.1 var(--mm-display); letter-spacing:-.02em; margin:0; }}
  .top p {{ margin:4px 0 0; color:#6b6f78; font-size:13px; }}
  .top .acts {{ margin-left:auto; display:flex; gap:8px; }}
  .btn {{ all:unset; box-sizing:border-box; cursor:pointer; display:inline-flex; align-items:center; gap:6px;
         height:36px; padding:0 16px; border-radius:10px; font:600 13px var(--mm-font);
         background:#fff; color:#16171a; border:1px solid #e2e3e7; transition:background .15s, transform .1s; }}
  .btn:hover {{ background:#f0f1f3; }}
  .btn:active {{ transform:translateY(1px); }}
  .btn.dark {{ background:#16171a; color:#fff; border-color:#16171a; }}
  .btn.dark:hover {{ background:#2a2c31; }}
  .btn[disabled] {{ opacity:.5; pointer-events:none; }}

  .grid {{ display:grid; grid-template-columns:minmax(0,1fr) 340px; gap:22px; align-items:start; }}
  .card {{ background:#fff; border:1px solid #ebecef; border-radius:16px; padding:20px 22px; margin-bottom:16px;
          box-shadow:0 1px 2px rgba(16,17,20,.04); }}
  .card h2 {{ font:700 15px/1.2 var(--mm-display); margin:0 0 4px; }}
  .card .hint {{ color:#6b6f78; font-size:12.5px; margin:0 0 16px; line-height:1.45; }}

  .field {{ margin-bottom:14px; }}
  .field:last-child {{ margin-bottom:0; }}
  .field > label {{ display:block; font-size:12px; font-weight:600; color:#6b6f78; margin-bottom:6px; }}
  input[type=text], input[type=email] {{
    width:100%; height:40px; padding:0 12px; border-radius:10px; font:14px var(--mm-font);
    background:#fafafb; border:1px solid #e2e3e7; color:#16171a; outline:none; transition:border-color .15s, box-shadow .15s; }}
  input[type=text]:focus, input[type=email]:focus {{ border-color:#1a9e5c; box-shadow:0 0 0 3px rgba(26,158,92,.15); background:#fff; }}
  .pair {{ display:grid; grid-template-columns:150px 1fr; gap:8px; }}

  .media {{ display:flex; gap:16px; align-items:center; margin-bottom:16px; }}
  .media img {{ width:84px; height:84px; object-fit:cover; border-radius:12px; border:1px solid #ebecef; background:#fafafb; }}
  .media img.wide {{ width:168px; height:84px; }}
  .media .pick input[type=file] {{ position:absolute; width:1px; height:1px; opacity:0; }}
  .media .fname {{ display:block; margin-top:6px; font-size:12px; color:#9a9ea6; }}

  .link-row {{ display:flex; align-items:center; gap:12px; padding:8px 0; border-top:1px solid #f0f1f3; }}
  .link-row:first-of-type {{ border-top:0; }}
  .link-name {{ width:96px; font-weight:600; font-size:13px; }}
  .link-row input[type=text] {{ flex:1; }}

  .switch {{ position:relative; display:inline-block; width:38px; height:22px; flex:none; cursor:pointer; }}
  .switch input {{ position:absolute; opacity:0; width:0; height:0; }}
  .switch i {{ position:absolute; inset:0; border-radius:999px; background:#d7d9de; transition:background .2s; }}
  .switch i::after {{ content:""; position:absolute; top:2px; left:2px; width:18px; height:18px; border-radius:50%;
                     background:#fff; box-shadow:0 1px 3px rgba(0,0,0,.2); transition:transform .2s; }}
  .switch input:checked + i {{ background:#1a9e5c; }}
  .switch input:checked + i::after {{ transform:translateX(16px); }}

  .auto {{ display:flex; align-items:flex-start; gap:14px; }}
  .auto .txt {{ flex:1; }}
  .auto-last {{ margin-top:12px; padding:10px 12px; border-radius:10px; background:#f6f7f8; font-size:12.5px; color:#6b6f78; line-height:1.45; }}
  .auto-last b {{ display:block; color:#16171a; font-weight:600; margin-bottom:2px; }}
  .auto-last.ok {{ background:#eef8f2; }}
  .auto-last.err {{ background:#fdf0ef; }}

  .side {{ position:sticky; top:18px; }}
  .phone {{ width:100%; aspect-ratio:390/760; border-radius:28px; overflow:hidden; background:#fff;
           border:8px solid #16171a; box-shadow:0 20px 50px rgba(16,17,20,.18); position:relative; }}
  .phone iframe {{ position:absolute; top:0; left:0; width:390px; height:760px; border:0;
                  transform-origin:0 0; }}
  .side .cap {{ text-align:center; font-size:12px; color:#9a9ea6; margin:10px 0 0; }}

  #status {{ display:none; margin-top:14px; padding:10px 12px; border-radius:10px; font-size:12.5px; white-space:pre-wrap; }}
  #status.ok {{ display:block; background:#eef8f2; color:#11643b; }}
  #status.err {{ display:block; background:#fdf0ef; color:#9b2b22; }}
  #status.busy {{ display:block; background:#f6f7f8; color:#6b6f78; }}
  @media (max-width: 900px) {{ .grid {{ grid-template-columns:1fr; }} .side {{ position:static; max-width:340px; margin:0 auto; }} }}
</style></head>
<body><div class="wrap">
  <div class="top">
    <div>
      <h1>Site</h1>
      <p>Your link page. Change anything below, then Publish.</p>
    </div>
    <div class="acts">
      <a class="btn" href="{LIVE_URL}" target="_blank" rel="noopener">Open live page</a>
      <button class="btn dark" type="submit" form="f" id="pub">Publish</button>
    </div>
  </div>

  <div class="grid">
   <form id="f">
    <div class="card">
      <div class="auto">
        <div class="txt">
          <h2>Automatic updates from the Plan</h2>
          <p class="hint" style="margin:0">When a release on the Plan is coming up, the site shows it as the next drop with its date.
            When it is marked posted, it becomes the latest drop. Cover art comes from the song's folder.</p>
        </div>
        <label class="switch" title="Let the Plan update the site"><input type="checkbox" id="auto" {chk(st.get("auto", True))}><i></i></label>
      </div>
      {last_html}
    </div>

    <div class="card">
      <h2>Latest drop</h2>
      <p class="hint">The card under the orbit. The Plan fills this in for you when automatic updates are on.</p>
      <div class="media">
        <img id="dc" src="{DROP_COVER_FILE}?v={cb}" alt="">
        <div class="pick">
          <label class="btn">Change cover<input type="file" name="drop_cover" accept="image/*" onchange="prev(this,'dc')"></label>
          <span class="fname" id="dc-name">Square artwork works best.</span>
        </div>
      </div>
      <div class="field"><label>Title</label>
        <input type="text" name="drop_title" value="{escape(data['drop_title'])}" placeholder="NO DAYS OFF"></div>
      <div class="field"><label>Line under the title</label>
        <input type="text" name="drop_subtitle" value="{escape(data['drop_subtitle'])}" placeholder="Single • Available on all platforms"></div>
      <div class="field"><label>Left button</label>
        <div class="pair"><input type="text" name="btn1_text" value="{escape(data['btn1_text'])}" placeholder="Spotify">
          <input type="text" name="btn1_url" value="{escape(data['btn1_url'])}" placeholder="https://open.spotify.com/..."></div></div>
      <div class="field"><label>Right button</label>
        <div class="pair"><input type="text" name="btn2_text" value="{escape(data['btn2_text'])}" placeholder="Apple Music">
          <input type="text" name="btn2_url" value="{escape(data['btn2_url'])}" placeholder="https://music.apple.com/..."></div></div>
    </div>

    <div class="card">
      <h2>Header photo</h2>
      <p class="hint">The photo across the top. It fades into white.</p>
      <div class="media" style="margin:0">
        <img class="wide" id="hp" src="{HEADER_PHOTO_FILE}?v={cb}" alt="">
        <div class="pick">
          <label class="btn">Change photo<input type="file" name="header_photo" accept="image/*" onchange="prev(this,'hp')"></label>
          <span class="fname" id="hp-name">A wide photo works best.</span>
        </div>
      </div>
    </div>

    <div class="card">
      <h2>Links</h2>
      <p class="hint">The icons around Top Stars. Switch one off to hide it.</p>
      {plat_rows}
    </div>

    <div class="card">
      <h2>Booking email</h2>
      <p class="hint">Opens in the visitor's mail app when they tap Booking &amp; Press.</p>
      <input type="email" name="booking_email" value="{escape(data['booking_email'])}" placeholder="itsshortyd@gmail.com">
    </div>
   </form>

   <aside class="side">
     <div class="phone" id="phone"><iframe id="pv" src="/index.html?v={cb}" title="Preview" tabindex="-1"></iframe></div>
     <p class="cap">Preview of this Mac's copy. Publish sends it live.</p>
     <div id="status"></div>
   </aside>
  </div>

<script>
  function prev(input, id) {{
    if (input.files && input.files[0]) {{
      document.getElementById(id).src = URL.createObjectURL(input.files[0]);
      document.getElementById(id + '-name').textContent = input.files[0].name + ' · not published yet';
    }}
  }}
  const phone = document.getElementById('phone'), pv = document.getElementById('pv');
  function fit() {{ const w = phone.clientWidth; pv.style.transform = 'scale(' + (w / 390) + ')'; pv.style.height = (phone.clientHeight * 390 / w) + 'px'; }}
  new ResizeObserver(fit).observe(phone); fit();

  document.getElementById('auto').addEventListener('change', async (e) => {{
    await fetch('/api/auto', {{ method: 'POST', headers: {{'Content-Type': 'application/json'}}, body: JSON.stringify({{auto: e.target.checked}}) }});
  }});

  const f = document.getElementById('f'), status = document.getElementById('status'), pub = document.getElementById('pub');
  f.addEventListener('submit', async (e) => {{
    e.preventDefault();
    if (!confirm('Publish these changes to your live page? It updates in a minute or two.')) return;
    status.className = 'busy'; status.textContent = 'Publishing…'; pub.disabled = true;
    try {{
      const res = await fetch('/save', {{ method: 'POST', body: new FormData(f) }});
      const data = await res.json();
      status.className = data.ok ? 'ok' : 'err';
      status.textContent = data.message;
      pv.src = '/index.html?v=' + Date.now();
    }} catch (err) {{
      status.className = 'err'; status.textContent = 'Something went wrong: ' + err;
    }}
    pub.disabled = false;
  }});
</script>
</div></body></html>"""


# ---------------------------------------------------------------- handler ----
def _serve_mm_ui(h):
    name = h.path.split("?")[0].rsplit("/", 1)[-1]
    if name in ("mm.css", "mm.js"):
        for up in Path(__file__).resolve().parents:
            f = up / "ui" / name
            if f.is_file():
                body = f.read_bytes()
                h.send_response(200)
                h.send_header("Content-Type", ("text/css" if name.endswith(".css") else "application/javascript") + "; charset=utf-8")
                h.send_header("Cache-Control", "no-cache")
                h.send_header("Content-Length", str(len(body)))
                h.end_headers()
                h.wfile.write(body)
                return
    h.send_response(404)
    h.send_header("Content-Length", "0")
    h.end_headers()


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=HERE, **kw)

    def log_message(self, *a):
        pass

    def _json(self, obj):
        out = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def do_GET(self):
        if self.path.split("?")[0] == "/api/auto":
            return self._json(auto_state())
        if self.path.startswith("/ui/"):
            return _serve_mm_ui(self)
        if self.path == "/" or self.path.startswith("/?"):
            body = editor_page().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_POST(self):
        if self.path in ("/api/auto", "/api/plan_drop"):
            n = int(self.headers.get("Content-Length", 0))
            try:
                b = json.loads(self.rfile.read(n) or b"{}")
            except Exception:
                b = {}
            if self.path == "/api/auto":
                st = auto_state(); st["auto"] = bool(b.get("auto")); save_auto(st)
                return self._json({"ok": True, "auto": st["auto"]})
            try:
                return self._json(apply_plan_drop(b))
            except Exception as e:
                return self._json({"ok": False, "message": "Site update failed: " + str(e)})
        if self.path != "/save":
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)
        ctype = self.headers.get("Content-Type", "")
        boundary = ctype.split("boundary=")[-1].encode()
        fields, files = parse_multipart(body, boundary)

        try:
            save_site_data(fields, files)
            ok, message = git_publish()
        except Exception as e:
            ok, message = False, "Error while saving: " + str(e)

        out = json.dumps({"ok": ok, "message": message}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


def main():
    os.makedirs(ASSETS, exist_ok=True)
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(("127.0.0.1", PORT), Handler) as httpd:
        url = f"http://localhost:{PORT}/"
        print("\n  Shorty D Page Editor is running.")
        print(f"  Opening {url}")
        print("  (Leave this window open while editing. Close it when done.)\n")
        try:
            webbrowser.open(url)
        except Exception:
            pass
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\n  Editor closed.")


if __name__ == "__main__":
    if "--plan-drop" in sys.argv:          # the Plan calls this even when the Site page isn't open
        try:
            res = apply_plan_drop(json.loads(sys.stdin.read() or "{}"))
        except Exception as e:
            res = {"ok": False, "message": "Site update failed: " + str(e)}
        print(json.dumps(res))
    else:
        main()
