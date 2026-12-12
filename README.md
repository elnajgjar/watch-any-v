# watch-any-video

Let Claude watch any video (Instagram, Facebook, TikTok, YouTube, X, a screen recording) the way a person does:
frames at every scene change (time written on each), a timestamped transcript, and the text shown on screen (OCR).

- `scripts/vidpack.py` turns a link or file into a small ZIP "pack" (a few MB, no video inside).
- `SKILL.md` tells Claude how to read the pack, explain the video, or turn its method into a skill.
- Arabic setup guide: [README_AR.md](README_AR.md)

## Install as a Claude skill
```
git clone https://github.com/elnajgjar/watch-any-v ~/.claude/skills/watch-any-video
```

## Run the tool on your own computer
```
python scripts/vidpack.py "https://www.instagram.com/reel/XXXX/"
```
Add `--install-whisper` for videos without subtitles and `--cookies-from-browser chrome` for login-only posts.
It prints the path of a `vidpack_*.zip`: upload that to Claude and ask it to explain the video.

Needs Python 3.9+. Missing pieces (yt-dlp, ffmpeg via imageio-ffmpeg, Pillow) are installed with pip after you confirm.
Tesseract (Arabic + English) is optional, for OCR.
