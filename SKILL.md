---
name: watch-any-video
description: Watch and explain any video the user sends from any platform (Instagram, Facebook, TikTok, YouTube, X, a screen recording, or a ready-made vidpack ZIP) by reading its frames, timestamped transcript and on-screen text, then explain it or turn its method into a skill. Use when the user sends a video link, a video file or a vidpack ZIP and says watch, explain, summarise, "اشرحلي الفيديو", "شوف الفيديو ده", "طلّع الخطوات", or "حوّله لـ skill".
---

# watch-any-video

Claude cannot play a video. It can do what a person does: **look** (frames), **listen** (transcript), **read** (text shown on screen).
`scripts/vidpack.py` produces all three. Two facts decide the workflow:

1. The cloud workspace blocks many sites (Instagram, Facebook...) and Whisper's model host. So links to those sites and speech-to-text often cannot run here.
2. The user's own computer can reach those sites and download Whisper. So the reliable route is: the user runs `vidpack.py` on their computer, then uploads the small ZIP it makes (a few MB, no video inside).

Always answer in the user's language (Egyptian Arabic by default for this user), with timestamps.

## 1. Work out what the user gave you

| Input | What to do |
|---|---|
| A **vidpack ZIP** (name starts with `vidpack_`) | Unzip into a new empty folder and go to step 3. Best case: has transcript, frames and OCR. |
| A **video file** (mp4, mov, webm...) | Run step 2 on the file. Frames and OCR work here; the transcript works only if the video has subtitles or Whisper can download (it usually cannot here, see Limits). |
| A **link** | Run step 2 once. If it fails with a 403/proxy message or a login message, do not retry other ways: go to step 2b. |
| Several of any of these | One `vidpack.py` call with all of them; each gets its own folder. |

## 2. Run the tool
```bash
python "<skill folder>/scripts/vidpack.py" "<link or file>" --out ./vp --lang auto
```
Useful options: `--lang ar` · `--height 720` (small text on screen) · `--prompt "ايه، كده، دلوقتي"` (dialect words for Whisper; never full sentences) · `--every 5` · `--scene 0.12` (more scene frames) · `--force-whisper` · `--cookies-from-browser chrome` (login-only posts, user's machine only).
It needs Python 3.9+, yt-dlp, ffmpeg, Pillow. If something is missing it prints the exact pip command; **ask the user before installing** (or pass `--yes` only after they agree). Tesseract (for OCR) and faster-whisper are optional.

### 2b. When this workspace cannot fetch the link
Say plainly which site was blocked, then give the user the two lines to run on their own computer (full guide: `README_AR.md`):
```
python vidpack.py "<their link>"
```
and ask them to upload the ZIP it prints at the end. Offer the alternatives: upload the downloaded or screen-recorded video, or paste the caption plus a few screenshots. Do not say you watched the video before you have its content.

## 3. Watch it for real
1. Read `WATCH.md` (source, caption written by the creator, duration, sheet index), then `transcript.txt` **completely**.
2. Open **every** image in `sheets/`. The time is written on each frame. Note what is shown and not said: screens, tools, numbers, prices, before/after, text overlays.
3. Read `ocr.txt` (text on screen). OCR is imperfect, especially Arabic: check doubtful words against the frame in `frames/` (frame names carry the time).
4. To read something small, open the matching file in `frames/`, or cut a sharper frame: `ffmpeg -ss <sec> -i video.mp4 -frames:v 1 zoom.png`.
5. Transcripts from auto subtitles or Whisper have errors in names, numbers and dialect. Fix them from context and frames; flag what you are unsure of.

## 4. Answer
Unless the user asked for something else, "explain the video" means:
- **The idea in one or two sentences.**
- **What is said and what is shown**, in order, with `[mm:ss]` next to each point.
- **The method as steps** someone can follow; tools, numbers, templates and scripts in the creator's own wording when they are the lesson.
- **Rules and the reason behind each; mistakes to avoid.**
- **Uncertainty**: anything you could not hear or read.
Keep what the video says apart from your own additions. If the user asks for a script or post in the same style, write it in their language, for their business and audience.

## 5. Turn it into a skill (only when asked)
1. Short kebab-case name for what the skill does (not the video title).
2. If `~/.claude/skills/<name>/` already exists, ask before changing it; offer to merge.
3. Write `SKILL.md`: `description` says *when* to use it; the body is *how to do the job* as instructions, adapted to the user's business and audience; long checklists go in `references/*.md`; end with **Sources** (link plus timestamps used). Several videos on one topic become one skill; note where they disagree.
4. Show the skill, say where it is saved, and give one example prompt that triggers it. For the user's account, deliver it with `propose_skills` (SKILL.md only) or as a packaged `.skill` file when it has extra files.

## Limits (say them when they matter)
- **No audio understanding beyond words.** If `transcript.txt` says `NO TRANSCRIPT`, you did not hear the video: say so, work from the frames, OCR and caption, and ask for a vidpack ZIP made on the user's computer. Never invent what was said.
- Frames are samples (scene changes plus evenly spaced), not every frame.
- Private, login-only or deleted posts need the user's own session (`--cookies-from-browser`) on their computer.
- Respect the creator: keep the method in your own words, with credit in Sources.
