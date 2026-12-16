"""Render film.html to MP4: one H.264 file per scene, joined without re-encoding, then the music is added.
Needs Python with playwright (and Chrome or Chromium) and ffmpeg on PATH.
  python render.py                 all scenes, then join + music
  python render.py 3 7             only scenes 3 and 7 (1-based), then join + music
"""
import base64
import os
import subprocess
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
FPS = 30
CHROME = os.environ.get("CHROME", "/usr/bin/google-chrome")
ENC = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p", "-r", str(FPS), "-g", "60",
       "-movflags", "+faststart"]


def render(only=None):
    OUT.mkdir(exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROME if Path(CHROME).exists() else None)
        page = b.new_page(viewport={"width": 1920, "height": 1080})
        page.goto((HERE / "film.html").as_uri())
        page.wait_for_timeout(800)
        cdp = page.context.new_cdp_session(page)
        scenes = page.evaluate("SCENES")
        for i, (start, dur) in enumerate(scenes, 1):
            if only and i not in only:
                continue
            final = OUT / f"scene{i:02d}.mp4"
            tmp = OUT / f"scene{i:02d}.part.mp4"
            n = round(dur * FPS) if i < len(scenes) else round(dur * FPS)
            ff = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg",
                                   "-i", "-", *ENC, str(tmp)], stdin=subprocess.PIPE)
            for k in range(n):
                page.evaluate(f"renderAt({start + k / FPS})")
                shot = cdp.send("Page.captureScreenshot", {"format": "jpeg", "quality": 92})
                ff.stdin.write(base64.b64decode(shot["data"]))
            ff.stdin.close()
            if ff.wait() != 0:
                raise SystemExit(f"ffmpeg failed on scene {i}")
            tmp.replace(final)
            print(f"scene {i}: {n} frames", flush=True)
        b.close()
    return len(scenes)


def join(count, music=HERE / "music.wav", target=HERE.parent.parent / "media" / "Titanium_Analytics_TS_WL_Demo.mp4"):
    lst = OUT / "list.txt"
    lst.write_text("".join(f"file 'scene{i:02d}.mp4'\n" for i in range(1, count + 1)))
    silent = OUT / "joined.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(silent)], check=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.stem + ".part.mp4")
    if music.exists():
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(silent), "-i", str(music), "-map", "0:v", "-map", "1:a", "-c:v", "copy",
                        "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(tmp)], check=True)
    else:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(silent), "-c", "copy", "-movflags", "+faststart", str(tmp)], check=True)
    tmp.replace(target)
    print("wrote", target)


if __name__ == "__main__":
    only = {int(a) for a in sys.argv[1:]} or None
    join(render(only))
