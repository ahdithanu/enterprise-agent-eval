"""
Generate a 30-40 second demo video of the Enterprise Agent Eval Harness.

Structure (full mode):
  1. Intro, 9s: Muse Video 2.0 clip of the mascot, with the tagline overlaid by ffmpeg.
  2. Middle, about 19s: real content. A Playwright screenshot of the GitHub repo page
     (GITHUB_REPO_URL) with a slow pan, then the latest harness report (eval_report.md,
     from the live run) rendered as a terminal-style slide.
  3. Outro, 7s: a clean end card with the repo URL and Ahdi's name.

With --skip-ai no Meta API call is made: the middle is stretched and the end card closes
the video, still landing between 30 and 40 seconds.

Requires ffmpeg on PATH (macOS: brew install ffmpeg) and Playwright's Chromium
(playwright install chromium).
"""

import argparse
import html
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import urlparse

import requests
from dotenv import load_dotenv

load_dotenv()

HERE = Path(__file__).resolve().parent

API_KEY = os.environ.get("MODEL_API_KEY")
BASE = "https://api.meta.ai/v1"

HEADERS = {
    "Authorization": f"Bearer {API_KEY}",
    "Content-Type": "application/json",
}

# Output format. Muse Video 2.0 outputs 1280x720 at 24 fps for 16:9.
WIDTH, HEIGHT, FPS = 1280, 720, 24
XFADE = 0.6  # seconds of crossfade between segments
MIN_TOTAL, MAX_TOTAL = 30.0, 40.0

# Segment lengths in seconds (before crossfades are subtracted).
INTRO_SECONDS = 9
FULL_GITHUB_SECONDS = 9.5
FULL_REPORT_SECONDS = 10.0
SKIP_GITHUB_SECONDS = 16.0
SKIP_REPORT_SECONDS = 15.5
OUTRO_SECONDS = 7.0

AUTHOR_NAME = "Ahdithan Uthayakumar"
TAGLINE = "Forward Deployed. Agents that work where the systems are."


def fail(msg: str):
    raise SystemExit(f"Error: {msg}")


# ---------------------------------------------------------------------------
# Meta Model API (Muse Video 2.0)
# ---------------------------------------------------------------------------

def create_video(prompt: str, image_url: str = None, duration: int = 8) -> str:
    payload = {
        "model": "muse-video-2.0",
        "prompt": prompt,
        "duration": duration,
        "ratio": "16:9",
    }
    if image_url:
        payload["reference_images"] = [{"image_url": image_url}]

    resp = requests.post(f"{BASE}/videos", headers=HEADERS, json=payload, timeout=30)
    if resp.status_code >= 400:
        try:
            err = resp.json().get("error", {})
            detail = err.get("message", resp.text)
            if err.get("param"):
                detail += f" (param: {err['param']})"
        except ValueError:
            detail = resp.text
        raise RuntimeError(f"Create video failed with HTTP {resp.status_code}: {detail}")
    return resp.json()["id"]


def poll_and_download(video_id: str, out_path: str = "demo.mp4"):
    print(f"Polling {video_id}...")
    deadline = time.time() + 15 * 60  # renders usually take 1 to 4 minutes
    while time.time() < deadline:
        resp = requests.get(f"{BASE}/videos/{video_id}", headers=HEADERS, timeout=30)
        if resp.status_code == 429:
            print("  rate limited, backing off")
            time.sleep(30)
            continue
        resp.raise_for_status()
        data = resp.json()
        status = data.get("status")
        print(f"  status: {status}")
        if status == "completed":
            content = None
            for attempt in range(5):
                content = requests.get(f"{BASE}/videos/{video_id}/content", headers=HEADERS, timeout=120)
                if content.status_code < 400:
                    break
                # The download can briefly return an error right after status flips to completed.
                print(f"  content download returned HTTP {content.status_code}, retrying")
                time.sleep(5)
            content.raise_for_status()
            with open(out_path, "wb") as f:
                f.write(content.content)
            print(f"Saved to {out_path}")
            return out_path
        if status == "failed":
            err = data.get("error") or {}
            msg = err.get("message", str(data))
            raise RuntimeError(
                f"Video {video_id} failed: {msg} "
                f"(code: {err.get('code')}, retryable: {err.get('retryable')})"
            )
        time.sleep(15)  # docs recommend polling every 10 to 20 seconds
    raise TimeoutError("Video generation timed out")


def generate_intro_clip(out_path: Path, ref_image: str) -> Path:
    prompt = (
        "A professional plush character wearing a dark scarf stands in a modern enterprise office "
        "in front of multiple system dashboards. Subtle camera push-in. Clean, confident, minimal motion. "
        "No on-screen text."
    )
    if ref_image:
        prompt = (
            "The plush character from @Image1, wearing a dark scarf, stands in a modern enterprise "
            "office in front of multiple system dashboards. Subtle camera push-in. Clean, confident, "
            "minimal motion. No on-screen text."
        )
    print("Creating Muse Video 2.0 intro clip...")
    vid_id = create_video(prompt, image_url=ref_image or None, duration=INTRO_SECONDS)
    poll_and_download(vid_id, str(out_path))
    return out_path


# ---------------------------------------------------------------------------
# ffmpeg helpers
# ---------------------------------------------------------------------------

def run(cmd):
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"Command failed: {' '.join(map(str, cmd))}\n{proc.stderr[-3000:]}")
    return proc.stdout


def probe_duration(path) -> float:
    out = run([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(path),
    ])
    return float(out.strip())


def has_audio(path) -> bool:
    out = run([
        "ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
        "-of", "csv=p=0", str(path),
    ])
    return bool(out.strip())


def find_font(bold: bool = False):
    candidates = [
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf" if bold else "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/Library/Fonts/Arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for c in candidates:
        if Path(c).exists():
            return c
    try:
        out = subprocess.run(["fc-match", "-f", "%{file}", "sans:bold" if bold else "sans"],
                             capture_output=True, text=True).stdout.strip()
        if out and Path(out).exists():
            return out
    except FileNotFoundError:
        pass
    return None


SILENT = "anullsrc=channel_layout=stereo:sample_rate=48000"

ENCODE = ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
          "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2"]


def normalize_clip(src: Path, dst: Path, seconds: float, caption: str = None, workdir: Path = None):
    """Scale/pad a clip to 1280x720 24fps, trim or hold to seconds, ensure an audio track."""
    vf = (f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease,"
          f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={FPS},"
          f"tpad=stop_mode=clone:stop_duration={seconds}")
    if caption:
        font = find_font(bold=True)
        cap_file = workdir / "caption.txt"
        cap_file.write_text(caption, encoding="utf-8")
        fontopt = f"fontfile='{font}':" if font else ""
        vf += (f",drawtext={fontopt}textfile='{cap_file}':fontsize=32:fontcolor=white:"
               f"borderw=2:bordercolor=black@0.6:box=1:boxcolor=black@0.45:boxborderw=18:"
               f"x=(w-text_w)/2:y=h-text_h-70")
    vf += ",format=yuv420p"
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(src)]
    if has_audio(src):
        cmd += ["-vf", vf, "-af", "aresample=48000,apad", "-map", "0:v:0", "-map", "0:a:0"]
    else:
        cmd += ["-f", "lavfi", "-i", SILENT, "-vf", vf, "-map", "0:v:0", "-map", "1:a:0"]
    cmd += ["-t", f"{seconds}", *ENCODE, str(dst)]
    run(cmd)
    return dst


def still_to_clip(png: Path, dst: Path, seconds: float, motion: str):
    """Turn a still PNG into a clip with a slow pan or zoom."""
    frames = int(round(seconds * FPS))
    last = max(frames - 1, 1)
    if motion == "pan_down":
        # Full-width page, slow vertical scroll from the top. zoompan is unreliable on very
        # tall images, so use crop with a time-based y instead.
        pre = f"scale={WIDTH}:-2,crop={WIDTH}:{HEIGHT}:0:'(ih-{HEIGHT})*min(t/{seconds},1)'"
        zp = None
    elif motion == "zoom_in":
        pre = f"scale={WIDTH * 2}:-2"
        zp = (f"zoompan=z='1+0.08*on/{last}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
              f":d={frames}:s={WIDTH}x{HEIGHT}:fps={FPS}")
    else:  # static
        pre = (f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease,"
               f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2")
        zp = None
    vf = pre + ("," + zp if zp else f",fps={FPS}") + ",setsar=1,format=yuv420p"
    run(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-framerate", str(FPS), "-i", str(png),
         "-f", "lavfi", "-i", SILENT, "-vf", vf, "-map", "0:v:0", "-map", "1:a:0",
         "-t", f"{seconds}", *ENCODE, str(dst)])
    return dst


def join_with_crossfades(clips, dst: Path):
    durations = [probe_duration(c) for c in clips]
    inputs = []
    for c in clips:
        inputs += ["-i", str(c)]
    parts = []
    for i in range(len(clips)):
        parts.append(f"[{i}:v]settb=AVTB,fps={FPS},format=yuv420p[v{i}]")
        parts.append(f"[{i}:a]aresample=48000[a{i}]")
    vprev, aprev = "[v0]", "[a0]"
    elapsed = durations[0]
    for i in range(1, len(clips)):
        offset = elapsed - XFADE
        parts.append(f"{vprev}[v{i}]xfade=transition=fade:duration={XFADE}:offset={offset:.3f}[vx{i}]")
        parts.append(f"{aprev}[a{i}]acrossfade=d={XFADE}[ax{i}]")
        vprev, aprev = f"[vx{i}]", f"[ax{i}]"
        elapsed = elapsed + durations[i] - XFADE
    run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", ";".join(parts),
         "-map", vprev, "-map", aprev, *ENCODE, "-movflags", "+faststart", str(dst)])
    return dst


# ---------------------------------------------------------------------------
# Real-content frames (Playwright)
# ---------------------------------------------------------------------------

PAGE_CSS = """
<style>
  * { box-sizing: border-box; }
  body { margin: 0; background: #0d1117; color: #e6edf3;
         font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; }
  .mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, "DejaVu Sans Mono", monospace; }
</style>
"""


def screenshot_github(url: str, out_png: Path):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1280, "height": 800}, device_scale_factor=2,
                                  color_scheme="dark")
        page = ctx.new_page()
        resp = page.goto(url, wait_until="networkidle", timeout=60000)
        if resp is None or resp.status >= 400:
            browser.close()
            fail(f"Could not load {url} (HTTP {resp.status if resp else 'no response'}). "
                 "Check GITHUB_REPO_URL; the repo must be public to screenshot it.")
        page.wait_for_timeout(1500)
        # Capture the top of the page only (header, file list, start of the README) so the
        # scroll stays readable instead of racing through a very long README.
        full_h = page.evaluate("document.documentElement.scrollHeight")
        clip_h = min(full_h, 800 * 3)
        page.screenshot(path=str(out_png), full_page=True,
                        clip={"x": 0, "y": 0, "width": 1280, "height": clip_h})
        browser.close()
    return out_png


def render_html_frame(body_html: str, out_png: Path):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT}, device_scale_factor=2)
        page.set_content(PAGE_CSS + body_html, wait_until="networkidle")
        page.screenshot(path=str(out_png))
        browser.close()
    return out_png


def find_report(explicit: str = None) -> Path:
    if explicit:
        p = Path(explicit)
        if not p.exists():
            fail(f"Report not found: {explicit}")
        return p
    latest = HERE / "eval_report.md"
    if latest.exists():
        return latest
    fail("No eval_report.md found. Run python eval_harness.py first, or pass --report.")


def render_report_frame(report: Path, out_png: Path):
    import markdown
    text = report.read_text(encoding="utf-8")
    # The video slide shows the summary and per-task table only; traces stay in the report file.
    if "### Failure-mode breakdown" in text:
        text = text.split("### Failure-mode breakdown")[0]
    if "### Per-task results" in text:
        # 13 rows do not fit on one slide: keep the difficulty breakdown and the hard tasks.
        head, table = text.split("### Per-task results")
        head = "\n".join(l for l in head.splitlines()
                         if not l.startswith(("Every number below", "Combined from two runs", "**Model API calls**", "- Tokens", "- Episode latency")))
        rows = [l for l in table.splitlines() if l.startswith("|")]
        keep = rows[:2] + [l for l in rows[2:] if "| hard |" in l]
        compact = []
        for l in keep:
            c = [x.strip() for x in l.strip("|").split("|")]
            compact.append("| " + " | ".join([c[0], c[2], c[3], c[6]]) + " |")
        text = head + "\n\n### Hard tasks\n\n" + "\n".join(compact)
    # Keep the report's own line breaks (Run / Model / Tasks) instead of merging them.
    body = markdown.markdown(text, extensions=["tables", "nl2br"])
    frame = f"""
    <div style="width:{WIDTH}px;height:{HEIGHT}px;padding:28px 40px;">
      <div style="height:100%;border:1px solid #30363d;border-radius:12px;background:#161b22;overflow:hidden;
                  display:flex;flex-direction:column;">
        <div style="display:flex;align-items:center;gap:8px;padding:12px 16px;background:#21262d;border-bottom:1px solid #30363d;">
          <span style="width:12px;height:12px;border-radius:50%;background:#ff5f57;"></span>
          <span style="width:12px;height:12px;border-radius:50%;background:#febc2e;"></span>
          <span style="width:12px;height:12px;border-radius:50%;background:#28c840;"></span>
          <span class="mono" style="margin-left:12px;color:#8b949e;font-size:15px;">{html.escape(report.name)}</span>
        </div>
        <div class="report mono" style="padding:18px 26px;font-size:15.5px;line-height:1.45;overflow:hidden;">
          {body}
        </div>
      </div>
    </div>
    <style>
      .report h1 {{ font-size: 24px; margin: 0 0 10px; color: #58a6ff; }}
      .report h2, .report h3 {{ font-size: 17px; margin: 8px 0 4px; }}
      .report ul {{ margin: 4px 0; }}
      .report p {{ margin: 4px 0; }}
      .report table {{ border-collapse: collapse; width: 100%; margin-top: 6px; font-size: 13.5px; }}
      .report th, .report td {{ border: 1px solid #30363d; padding: 3px 9px; text-align: left; vertical-align: top; }}
      .report th {{ background: #21262d; color: #f0f6fc; }}
      .report td {{ color: #c9d1d9; }}
      .report strong {{ color: #f0f6fc; }}
    </style>
    """
    return render_html_frame(frame, out_png)


def display_url(url: str) -> str:
    u = urlparse(url)
    return (u.netloc + u.path).rstrip("/")


def render_end_card(repo_url: str, out_png: Path):
    frame = f"""
    <div style="width:{WIDTH}px;height:{HEIGHT}px;display:flex;flex-direction:column;align-items:center;
                justify-content:center;text-align:center;background:radial-gradient(circle at 50% 40%, #1b2330, #0d1117 70%);">
      <div style="font-size:26px;letter-spacing:3px;color:#8b949e;text-transform:uppercase;">Enterprise Agent Eval Harness</div>
      <div style="font-size:42px;font-weight:700;margin-top:22px;color:#f0f6fc;white-space:nowrap;">{html.escape(TAGLINE)}</div>
      <div class="mono" style="font-size:32px;margin-top:40px;color:#58a6ff;">{html.escape(display_url(repo_url))}</div>
      <div style="font-size:28px;margin-top:28px;color:#c9d1d9;">{html.escape(AUTHOR_NAME)}</div>
    </div>
    """
    return render_html_frame(frame, out_png)


def render_intro_card(out_png: Path):
    frame = f"""
    <div style="width:{WIDTH}px;height:{HEIGHT}px;display:flex;flex-direction:column;align-items:center;
                justify-content:center;text-align:center;background:radial-gradient(circle at 50% 40%, #1b2330, #0d1117 70%);">
      <div style="font-size:26px;letter-spacing:3px;color:#8b949e;text-transform:uppercase;">Built on Meta Model API</div>
      <div style="font-size:58px;font-weight:700;margin-top:22px;color:#f0f6fc;">Enterprise Agent Eval Harness</div>
      <div style="font-size:32px;margin-top:30px;color:#c9d1d9;">{html.escape(TAGLINE)}</div>
    </div>
    """
    return render_html_frame(frame, out_png)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def parse_args():
    ap = argparse.ArgumentParser(description="Build a 30-40s demo video of the eval harness.")
    ap.add_argument("--skip-ai", action="store_true",
                    help="No Meta API calls. Builds the GitHub and report middle plus the end card only.")
    ap.add_argument("--title-card", action="store_true",
                    help="With --skip-ai, also add a rendered title card at the start (still no API calls).")
    ap.add_argument("--repo-url", default=os.environ.get("GITHUB_REPO_URL", ""),
                    help="GitHub repo URL to screenshot. Defaults to GITHUB_REPO_URL.")
    ap.add_argument("--report", default=None,
                    help="Report markdown to show. Defaults to eval_report.md.")
    ap.add_argument("--intro-clip", default=None,
                    help="Reuse an existing intro MP4 instead of calling Muse Video 2.0. "
                         "Defaults to assets/intro.mp4 when that file exists.")
    ap.add_argument("--new-intro", action="store_true",
                    help="Generate a new Muse Video 2.0 intro even if assets/intro.mp4 exists.")
    ap.add_argument("-o", "--output", default="demo.mp4", help="Output MP4 path (default demo.mp4).")
    ap.add_argument("--keep-work", action="store_true", help="Keep intermediate files.")
    return ap.parse_args()


def main():
    args = parse_args()

    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        fail("ffmpeg/ffprobe not found on PATH. On macOS run: brew install ffmpeg")
    try:
        import playwright  # noqa: F401
        import markdown  # noqa: F401
    except ImportError as e:
        fail(f"{e.name} is not installed. Run: pip install -r requirements.txt && playwright install chromium")

    repo_url = (args.repo_url or "").strip()
    if not repo_url:
        fail("GITHUB_REPO_URL is not set. Put your public GitHub repo URL in .env "
             "(GITHUB_REPO_URL=https://github.com/<you>/<repo>) or pass --repo-url.")
    if not repo_url.startswith(("http://", "https://")):
        fail(f"GITHUB_REPO_URL must be a full URL, got: {repo_url}")

    saved_intro = HERE / "assets" / "intro.mp4"
    if not args.intro_clip and not args.skip_ai and not args.new_intro and saved_intro.exists():
        args.intro_clip = str(saved_intro)
        print(f"Using saved intro clip {saved_intro} (pass --new-intro to regenerate).")
    use_ai = not args.skip_ai and not args.intro_clip
    if use_ai and not API_KEY:
        fail("Set MODEL_API_KEY, or run with --skip-ai to build the video without calling Muse Video 2.0.")
    if args.intro_clip and not Path(args.intro_clip).exists():
        fail(f"Intro clip not found: {args.intro_clip}")

    report = find_report(args.report)
    ref_image = os.environ.get("REFERENCE_IMAGE_URL", "").strip()
    out_path = Path(args.output).resolve()

    workdir = Path(tempfile.mkdtemp(prefix="eval_demo_"))
    try:
        clips = []
        has_intro = use_ai or bool(args.intro_clip) or args.title_card

        if use_ai:
            intro_raw = generate_intro_clip(workdir / "intro_raw.mp4", ref_image)
            clips.append(normalize_clip(intro_raw, workdir / "intro.mp4", INTRO_SECONDS,
                                        caption=TAGLINE, workdir=workdir))
        elif args.intro_clip:
            clips.append(normalize_clip(Path(args.intro_clip), workdir / "intro.mp4", INTRO_SECONDS,
                                        caption=TAGLINE, workdir=workdir))
        elif args.title_card:
            png = render_intro_card(workdir / "title.png")
            clips.append(still_to_clip(png, workdir / "intro.mp4", INTRO_SECONDS, "zoom_in"))

        gh_secs = FULL_GITHUB_SECONDS if has_intro else SKIP_GITHUB_SECONDS
        rp_secs = FULL_REPORT_SECONDS if has_intro else SKIP_REPORT_SECONDS

        print(f"Screenshotting {repo_url} ...")
        gh_png = screenshot_github(repo_url, workdir / "github.png")
        clips.append(still_to_clip(gh_png, workdir / "github.mp4", gh_secs, "pan_down"))

        print(f"Rendering report from {report.name} ...")
        rp_png = render_report_frame(report, workdir / "report.png")
        clips.append(still_to_clip(rp_png, workdir / "report.mp4", rp_secs, "zoom_in"))

        end_png = render_end_card(repo_url, workdir / "end.png")
        clips.append(still_to_clip(end_png, workdir / "end.mp4", OUTRO_SECONDS, "static"))

        print("Joining segments with crossfades ...")
        join_with_crossfades(clips, out_path)
    finally:
        if args.keep_work:
            print(f"Work files kept in {workdir}")
        else:
            shutil.rmtree(workdir, ignore_errors=True)

    total = probe_duration(out_path)
    print(f"Saved {out_path} ({total:.2f}s)")
    if not (MIN_TOTAL <= total <= MAX_TOTAL):
        fail(f"Final duration {total:.2f}s is outside {MIN_TOTAL:.0f}-{MAX_TOTAL:.0f}s.")
    print(f"Duration check passed: {total:.2f}s is within {MIN_TOTAL:.0f}-{MAX_TOTAL:.0f}s.")


if __name__ == "__main__":
    main()
