#!/usr/bin/env python3
"""vidpack: turn ANY video (link or file) into a small "pack" that Claude can read.

  eyes  -> frames at every scene change + evenly spaced frames, with the time burned onto contact sheets
  ears  -> timestamped transcript (platform subtitles first, Whisper if there are none)
  text  -> OCR of the text that appears on screen (Arabic + English), with timestamps

Run it where the network can reach the site (your own computer), then upload the ZIP to Claude.
Claude can also run it on a video file you upload.

Examples:
  python vidpack.py "https://www.instagram.com/reel/XXXX/"
  python vidpack.py "https://www.facebook.com/reel/123" --cookies-from-browser chrome
  python vidpack.py link1 link2 file.mp4
  python vidpack.py --list links.txt --lang ar
  python vidpack.py video.mp4 --prompt "ايه، كده، دلوقتي"      # dialect hint for Whisper

Output (default ./vidpack_out): one folder per video + vidpack_<time>.zip (no video file inside, a few MB).
"""
import argparse
import glob
import html
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

PY = sys.executable


def log(msg):
    print(f"[vidpack] {msg}", flush=True)


def ts(sec):
    sec = int(sec)
    h, m, s = sec // 3600, sec % 3600 // 60, sec % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def run(cmd, capture=True, check=False):
    return subprocess.run(cmd, check=check, text=True, encoding="utf-8", errors="replace",
                          stdout=subprocess.PIPE if capture else None,
                          stderr=subprocess.PIPE if capture else None)


# ---------------------------------------------------------------- tools
def has_module(name):
    return importlib.util.find_spec(name) is not None


def ffmpeg_exe():
    p = shutil.which("ffmpeg")
    if p:
        return p
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def ytdlp_base():
    if has_module("yt_dlp"):
        return [PY, "-m", "yt_dlp"]
    p = shutil.which("yt-dlp")
    return [p] if p else None


def pip_install(pkgs):
    cmd = [PY, "-m", "pip", "install", "-U", *pkgs]
    if run(cmd, capture=False).returncode == 0:
        return True
    return run(cmd + ["--break-system-packages"], capture=False).returncode == 0


def ensure_tools(a, need_download):
    """Check what is missing, show the exact pip command, ask before installing (unless --yes)."""
    missing = []  # (what, pip package)
    if need_download and not ytdlp_base():
        missing.append(("yt-dlp (downloads the video)", "yt-dlp"))
    if not ffmpeg_exe():
        missing.append(("ffmpeg (cuts frames and audio)", "imageio-ffmpeg"))
    if not has_module("PIL"):
        missing.append(("Pillow (contact sheets)", "pillow"))
    if not missing:
        return
    pkgs = [p for _, p in missing]
    cmd = f"{os.path.basename(PY)} -m pip install -U {' '.join(pkgs)}"
    log("missing: " + ", ".join(w for w, _ in missing))
    log(f"install command: {cmd}")
    ok = a.yes
    if not ok and sys.stdin and sys.stdin.isatty():
        ok = input("Install them now with pip? [y/N] ").strip().lower() in ("y", "yes", "ي", "نعم")
    if not ok:
        sys.exit("[vidpack] stopped: run the command above (or add --yes) and try again.")
    if not pip_install(pkgs):
        sys.exit("[vidpack] pip install failed. Run the command above yourself and read the error.")
    importlib.invalidate_caches()


def probe_duration(ff, path):
    r = run([ff, "-i", path])
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", r.stderr or "")
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0.0


def probe_size(ff, path):
    r = run([ff, "-i", path])
    m = re.search(r"Video:.*?,\s*(\d{2,5})x(\d{2,5})", r.stderr or "")
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


# ---------------------------------------------------------------- download
def ytdlp_cmd(a, ff):
    cmd = ytdlp_base() + ["--no-warnings", "--no-playlist", "--socket-timeout", "20", "--retries", "3",
                          "--fragment-retries", "3"]
    if ff:
        cmd += ["--ffmpeg-location", ff]
    if a.cookies_from_browser:
        cmd += ["--cookies-from-browser", a.cookies_from_browser]
    if a.cookies:
        cmd += ["--cookies", a.cookies]
    return cmd


def explain_failure(err):
    e = (err or "").lower()
    if any(k in e for k in ("login", "log in", "cookies", "rate-limit", "empty media", "not available", "private")):
        return ("the site wants a login. Add  --cookies-from-browser chrome  (or firefox/edge) while you are "
                "logged in to that site in the browser, or download the video and give the file instead.")
    if "403" in e or "connect_rejected" in e or "proxy" in e:
        return "this machine's network blocks that site. Run vidpack on your own computer and upload the ZIP."
    if "unsupported url" in e:
        return "yt-dlp does not support this link. Open the video, download or screen-record it, and give the file."
    return "update yt-dlp (python -m pip install -U yt-dlp) and retry; if it still fails, give the video as a file."


def get_info(cmd, src):
    r = run(cmd + ["-J", src])
    try:
        info = json.loads(r.stdout)
    except ValueError:
        info = None
    if not isinstance(info, dict):
        tail = (r.stderr or "").strip().splitlines()[-4:]
        log("could not read this link: " + " | ".join(tail))
        log("hint: " + explain_failure(r.stderr))
        return None
    if info.get("_type") == "playlist" and info.get("entries"):
        info = next((e for e in info["entries"] if e), info)
    return info


def choose_sub(info, langs):
    """One subtitle track in the video's own language (manual first, then auto). Never auto-translated tracks."""
    manual, auto = info.get("subtitles") or {}, info.get("automatic_captions") or {}
    own = (info.get("language") or "").split("-")[0]
    wanted = [l for l in (langs + [own, "ar", "en"]) if l]
    for l in wanted:
        for k in manual:
            if k.split("-")[0] == l and k != "live_chat":
                return k
    for l in wanted:
        for k in (f"{l}-orig", l):
            if k in auto:
                return k
    return None


def get_subs(cmd, src, out, key):
    run(cmd + ["--skip-download", "--write-subs", "--write-auto-subs", "--sub-langs", key,
               "--sub-format", "vtt/best", "--convert-subs", "vtt", "-o", os.path.join(out, "video.%(ext)s"), src])
    subs = sorted(glob.glob(os.path.join(out, "video.*.vtt")))
    return subs[0] if subs else None


def get_media(cmd, src, out, kind, height):
    if kind == "video":
        fmt = f"bv*[height<={height}][vcodec^=avc1]/bv*[height<={height}]/b[height<={height}]/wv*/b"
        stem = "video"
    else:
        fmt, stem = "ba/b", "audio"
    run(cmd + ["-f", fmt, "-o", os.path.join(out, stem + ".%(ext)s"), src], capture=False)
    found = [p for p in glob.glob(os.path.join(out, stem + ".*"))
             if not p.endswith((".part", ".ytdl", ".json", ".vtt"))]
    return found[0] if found else None


# ---------------------------------------------------------------- ears
def vtt_to_lines(path):
    lines, last, cue = [], "", None
    for raw in open(path, encoding="utf-8", errors="replace"):
        raw = raw.strip()
        m = re.match(r"(\d+):(\d+):(\d+)[.,]\d+\s+-->", raw) or re.match(r"(\d+):(\d+)[.,]\d+\s+-->", raw)
        if m:
            g = [int(x) for x in m.groups()]
            cue = g[0] * 3600 + g[1] * 60 + g[2] if len(g) == 3 else g[0] * 60 + g[1]
            continue
        if not raw or raw.startswith(("WEBVTT", "Kind:", "Language:", "NOTE")) or raw.isdigit() or cue is None:
            continue
        text = html.unescape(re.sub(r"<[^>]+>", "", raw)).strip()
        if not text or text == last or (last and last.endswith(text)):
            continue
        if last and text.startswith(last):
            text = text[len(last):].strip()
            if not text:
                continue
        lines.append((cue, text))
        last = text
    return lines


def group(lines, every=12):
    out, buf, start = [], [], None
    for s, t in lines:
        if start is None:
            start = s
        buf.append(t)
        if s - start >= every:
            out.append((start, " ".join(buf)))
            buf, start = [], None
    if buf:
        out.append((start, " ".join(buf)))
    return out


def whisper(path, lang, model, prompt):
    from faster_whisper import WhisperModel
    import ctranslate2
    dev, comp = ("cuda", "float16") if ctranslate2.get_cuda_device_count() > 0 else ("cpu", "int8")
    log(f"transcribing with Whisper {model} on {dev} (first run downloads the model)...")
    m = WhisperModel(model, device=dev, compute_type=comp)
    segs, info = m.transcribe(path, language=None if lang == "auto" else lang, initial_prompt=prompt,
                              beam_size=5, vad_filter=True)
    res = [(s.start, s.text.strip()) for s in segs if s.text.strip()]
    return res, getattr(info, "language", None)


def get_transcript(a, cmd, src, local, info, out, dur):
    """returns (paragraphs, note)"""
    langs = [] if a.lang == "auto" else [a.lang]
    if not local and not a.force_whisper:
        key = choose_sub(info, langs)
        if key:
            sub = get_subs(cmd, src, out, key)
            if sub:
                lines = group(vtt_to_lines(sub))
                if lines:
                    return lines, f"platform subtitles ({os.path.basename(sub)})"
    if not has_module("faster_whisper"):
        if a.install_whisper or a.yes:
            log("installing faster-whisper ...")
            pip_install(["faster-whisper"])
            importlib.invalidate_caches()
        if not has_module("faster_whisper"):
            return [], ("NO TRANSCRIPT: the video has no subtitles and faster-whisper is not installed. "
                        "Install: python -m pip install -U faster-whisper  (then run again)")
    audio = src if local else get_media(cmd, src, out, "audio", a.height)
    if not audio:
        return [], "NO TRANSCRIPT: could not get the audio"
    model = a.whisper or ("large-v3-turbo" if dur and dur <= 600 else "small")
    try:
        segs, detected = whisper(audio, a.lang, model, a.prompt)
    except Exception as e:  # model download blocked, out of memory...
        return [], f"NO TRANSCRIPT: Whisper failed ({type(e).__name__}: {str(e)[:200]})"
    if not segs:
        return [], f"Whisper {model}: no speech detected (music only or silence)"
    return group(segs), f"Whisper {model} (language: {detected or a.lang})"


# ---------------------------------------------------------------- eyes
def scene_times(ff, video, thr, min_gap=1.0, cap=40):
    r = run([ff, "-v", "info", "-i", video, "-vf", f"select='gt(scene,{thr})',showinfo", "-an", "-f", "null", "-"])
    ts_ = [float(x) for x in re.findall(r"pts_time:([0-9.]+)", r.stderr or "")]
    keep = []
    for t in ts_:
        if not keep or t - keep[-1] >= min_gap:
            keep.append(t)
    if len(keep) > cap:
        step = len(keep) / cap
        keep = [keep[int(i * step)] for i in range(cap)]
    return keep


def pick_times(dur, every, scenes, max_frames):
    if not every:
        every = min(60, max(2, round(dur / 40))) if dur else 5
    last = max(dur - 0.3, 0)
    uniform = []
    t = min(0.5, last)
    while t <= last:
        uniform.append(t)
        t += every
    merged = [(s, "scene") for s in scenes]
    for u in uniform:
        if all(abs(u - s) >= 1.0 for s in scenes):
            merged.append((u, "even"))
    merged.sort()
    if len(merged) > max_frames:  # thin the evenly spaced ones first
        evens = [m for m in merged if m[1] == "even"]
        sc = [m for m in merged if m[1] == "scene"]
        room = max(max_frames - len(sc), 8)
        step = max(len(evens) / room, 1)
        evens = [evens[int(i * step)] for i in range(min(room, len(evens)))]
        merged = sorted(sc + evens)[:max_frames]
    return [round(m[0], 2) for m in merged], every


def extract_frames(ff, video, out, times, maxw=720):
    fdir = os.path.join(out, "frames")
    os.makedirs(fdir, exist_ok=True)
    got = []
    for i, t in enumerate(times, 1):
        name = f"f_{i:03d}_at_{ts(t).replace(':', '-')}.jpg"
        p = os.path.join(fdir, name)
        run([ff, "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", video, "-frames:v", "1",
             "-vf", f"scale='min({maxw},iw)':-2", "-q:v", "3", p])
        if os.path.isfile(p):
            got.append((t, p))
    return got


def make_sheets(got, out):
    from PIL import Image, ImageDraw, ImageFont
    if not got:
        return []
    sdir = os.path.join(out, "sheets")
    os.makedirs(sdir, exist_ok=True)
    w0, h0 = Image.open(got[0][1]).size
    portrait = h0 > w0
    cols, rows, cw, ch = (6, 2, 270, 480) if portrait else (4, 4, 480, 270)
    per = cols * rows
    try:
        font = ImageFont.load_default(size=22)
    except Exception:
        font = ImageFont.load_default()
    sheets = []
    for si in range(0, len(got), per):
        chunk = got[si:si + per]
        used_rows = -(-len(chunk) // cols)  # ceil: do not leave empty black rows
        img = Image.new("RGB", (cols * cw + (cols + 1) * 6, used_rows * ch + (used_rows + 1) * 6), (0, 0, 0))
        for k, (t, p) in enumerate(chunk):
            fr = Image.open(p).convert("RGB")
            fr.thumbnail((cw, ch))
            x = 6 + (k % cols) * (cw + 6) + (cw - fr.width) // 2
            y = 6 + (k // cols) * (ch + 6) + (ch - fr.height) // 2
            img.paste(fr, (x, y))
            d = ImageDraw.Draw(img)
            label = ts(t)
            d.rectangle([x, y, x + 8 + 12 * len(label), y + 28], fill=(0, 0, 0))
            d.text((x + 4, y + 2), label, fill=(255, 230, 0), font=font)
        sp = os.path.join(sdir, f"sheet_{si // per + 1:02d}.jpg")
        img.save(sp, quality=85)
        sheets.append((sp, chunk[0][0], chunk[-1][0], len(chunk)))
    return sheets


# ---------------------------------------------------------------- on-screen text
def ocr_langs():
    exe = shutil.which("tesseract")
    if not exe:
        return None, None
    r = run([exe, "--list-langs"])
    have = set((r.stdout or "").split())
    langs = [l for l in ("ara", "eng") if l in have]
    return exe, "+".join(langs) if langs else None


def ocr_frames(got, exe, langs):
    res, prev = [], ""
    for t, p in got:
        r = run([exe, p, "stdout", "-l", langs, "--psm", "6"])
        txt = " | ".join(l.strip() for l in (r.stdout or "").splitlines() if len(re.sub(r"\W", "", l)) >= 3)
        if len(re.sub(r"\W", "", txt)) < 6 or txt == prev:
            continue
        res.append((t, txt))
        prev = txt
    return res


# ---------------------------------------------------------------- one video
def safe(s):
    return re.sub(r"[^\w-]+", "_", s, flags=re.UNICODE).strip("_")[:40] or "video"


def process(a, src, root, ff, used):
    local = os.path.isfile(src)
    cmd = None if local else ytdlp_cmd(a, ff)
    if local:
        info = {"title": os.path.basename(src), "webpage_url": os.path.abspath(src)}
        name = safe(os.path.splitext(os.path.basename(src))[0])
    else:
        log(f"reading info: {src}")
        info = get_info(cmd, src)
        if not info:
            return None
        name = safe(f"{info.get('extractor_key', 'site')}_{info.get('id', 'video')}")
    n = used.get(name, 0)
    used[name] = n + 1
    out = os.path.join(root, name if not n else f"{name}_{n + 1}")
    os.makedirs(out, exist_ok=True)
    json.dump(info, open(os.path.join(out, "info.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    dur = float(info.get("duration") or 0) or (probe_duration(ff, src) if local else 0)
    log(f"[{name}] ears: transcript")
    paras, tnote = get_transcript(a, cmd, src, local, info, out, dur)
    with open(os.path.join(out, "transcript.txt"), "w", encoding="utf-8") as f:
        if paras:
            for s, t in paras:
                f.write(f"[{ts(s)}] {t}\n")
        else:
            f.write(f"({tnote})\n")

    log(f"[{name}] eyes: frames")
    video = src if local else get_media(cmd, src, out, "video", a.height)
    got, sheets, every, scenes, ocr = [], [], 0, [], []
    if video:
        dur = dur or probe_duration(ff, video)
        if not a.no_scenes and dur:
            scenes = scene_times(ff, video, a.scene)
        times, every = pick_times(dur, a.every, scenes, a.max_frames)
        got = extract_frames(ff, video, out, times)
        sheets = make_sheets(got, out)
        exe, langs = (None, None) if a.no_ocr else ocr_langs()
        if exe and langs and got:
            log(f"[{name}] text on screen (OCR: {langs})")
            ocr = ocr_frames(got, exe, langs)
        with open(os.path.join(out, "ocr.txt"), "w", encoding="utf-8") as f:
            if ocr:
                for t, txt in ocr:
                    f.write(f"[{ts(t)}] {txt}\n")
            else:
                f.write("(no on-screen text found, or tesseract is not installed)\n")
    else:
        log(f"[{name}] WARNING: could not get the video, so no frames")

    md = [f"# {info.get('title') or name}", "",
          f"- Source: {info.get('webpage_url') or src}",
          f"- Uploader: {info.get('channel') or info.get('uploader') or '?'}",
          f"- Duration: {ts(dur)}",
          f"- Transcript: transcript.txt ({len(paras)} paragraphs) <- {tnote}",
          (f"- Frames: {len(got)} in frames/ ({len(scenes)} at scene changes, rest every {every:g}s); "
           f"{len(sheets)} contact sheets in sheets/ with the time written on every frame"
           if got else "- Frames: NONE (video could not be downloaded)"),
          f"- On-screen text: ocr.txt ({len(ocr)} entries)" if got else "", ""]
    desc = (info.get("description") or "").strip()
    if desc:
        md += ["## Caption / description (written by the creator)", desc[:3000], ""]
    chapters = info.get("chapters") or []
    if chapters:
        md += ["## Chapters"] + [f"- [{ts(c.get('start_time', 0))}] {c.get('title', '')}" for c in chapters] + [""]
    if sheets:
        md += ["## Sheet index"] + [f"- sheets/{os.path.basename(p)}: {ts(a_)} -> {ts(b_)} ({n_} frames)"
                                     for p, a_, b_, n_ in sheets] + [""]
    md += ["## How to read it", "1. transcript.txt completely.", "2. every sheet in sheets/.",
           "3. ocr.txt for text that is shown but not said.", "4. frames/ to zoom into one moment."]
    open(os.path.join(out, "WATCH.md"), "w", encoding="utf-8").write("\n".join(md) + "\n")
    if not a.keep_video:
        for p in glob.glob(os.path.join(out, "video.*")) + glob.glob(os.path.join(out, "audio.*")):
            if not p.endswith(".vtt") and not local:
                try:
                    os.remove(p)
                except OSError:
                    pass
    log(f"[{name}] done: {len(paras)} transcript paragraphs, {len(got)} frames, {len(ocr)} on-screen texts")
    return out


def main():
    ap = argparse.ArgumentParser(description="Turn any video into a pack Claude can read.")
    ap.add_argument("inputs", nargs="*", help="links and/or video files")
    ap.add_argument("--list", help="text file with one link or path per line")
    ap.add_argument("--out", default="vidpack_out")
    ap.add_argument("--lang", default="auto", help="ar, en, ... or auto")
    ap.add_argument("--every", type=float, default=0, help="seconds between evenly spaced frames (default: auto)")
    ap.add_argument("--no-scenes", action="store_true", help="do not add frames at scene changes")
    ap.add_argument("--scene", type=float, default=0.18, help="scene-change sensitivity (lower = more frames)")
    ap.add_argument("--max-frames", type=int, default=100)
    ap.add_argument("--height", type=int, default=480, help="download height (720 if small text matters)")
    ap.add_argument("--whisper", default=None, help="small | medium | large-v3-turbo | large-v3")
    ap.add_argument("--force-whisper", action="store_true", help="ignore platform subtitles")
    ap.add_argument("--prompt", default=None, help="a few dialect words for Whisper, never full sentences")
    ap.add_argument("--no-ocr", action="store_true")
    ap.add_argument("--cookies-from-browser", default=None, help="chrome | firefox | edge | safari")
    ap.add_argument("--cookies", default=None, help="cookies.txt file")
    ap.add_argument("--keep-video", action="store_true")
    ap.add_argument("--no-zip", action="store_true")
    ap.add_argument("--install-whisper", action="store_true", help="pip install faster-whisper if missing")
    ap.add_argument("--yes", "-y", action="store_true", help="install missing pip packages without asking")
    a = ap.parse_args()

    items = list(a.inputs)
    if a.list:
        items += [l.strip() for l in open(a.list, encoding="utf-8") if l.strip() and not l.startswith("#")]
    if not items:
        ap.print_help()
        sys.exit(1)

    ensure_tools(a, need_download=any(not os.path.isfile(i) for i in items))
    ff = ffmpeg_exe()
    root = os.path.abspath(a.out)
    os.makedirs(root, exist_ok=True)
    used, done, failed = {}, [], []
    for src in items:
        try:
            r = process(a, src, root, ff, used)
        except KeyboardInterrupt:
            raise
        except Exception as e:
            log(f"FAILED {src}: {type(e).__name__}: {e}")
            r = None
        (done if r else failed).append(r or src)

    if done and not a.no_zip:
        zp = os.path.join(root, f"vidpack_{time.strftime('%Y%m%d_%H%M')}.zip")
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
            for d in done:
                for dp, _, fs in os.walk(d):
                    for f in fs:
                        if f.endswith((".mp4", ".webm", ".mkv", ".m4a", ".mov", ".part")) and not a.keep_video:
                            continue
                        full = os.path.join(dp, f)
                        z.write(full, os.path.relpath(full, root))
        log(f"ZIP ready: {zp}  ({os.path.getsize(zp) / 1e6:.1f} MB)  <- upload this file to Claude")
    for d in done:
        log(f"folder: {d}")
    if failed:
        log("not processed: " + ", ".join(failed))
        sys.exit(2)


if __name__ == "__main__":
    main()
