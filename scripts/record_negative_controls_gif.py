#!/usr/bin/env python3
"""Record an animated GIF from a real offline negative_controls.py run.

The script runs `python negative_controls.py` with model API keys unset, writes
the report to a temporary file so saved results stay unchanged, and draws the
captured stdout plus the caught-control rows into assets/negative-controls.gif.

These frames show scripted traces, not model runs.

Usage:
  pip install pillow
  python scripts/record_negative_controls_gif.py
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError as exc:  # pragma: no cover - import guard for the CLI
    raise SystemExit(
        "Pillow is required to draw GIF frames. Install it with: pip install pillow"
    ) from exc

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DEFAULT_OUT = ROOT / "assets" / "negative-controls.gif"
SAVED_REPORT = ROOT / "negative_controls_report.md"
SAVED_RESULTS = (
    ROOT / "results.json",
    ROOT / "baseline_results.json",
    ROOT / "model_comparison_results.json",
    ROOT / "eval_report.md",
    ROOT / "baseline_report.md",
    ROOT / "model_comparison_report.md",
    SAVED_REPORT,
    ROOT / "GO_LIVE.md",
)

WIDTH, HEIGHT = 960, 540
FPS = 8
MAX_GIF_BYTES = 10 * 1024 * 1024
COMMAND = "python negative_controls.py"

BG = (13, 17, 23)
PANEL = (22, 27, 34)
BORDER = (48, 54, 61)
TEXT = (230, 237, 243)
MUTED = (139, 148, 158)
GREEN = (63, 185, 80)
BLUE = (88, 166, 255)
AMBER = (210, 153, 34)
RED = (248, 81, 73)
PROMPT = (126, 231, 135)

FONT_CANDIDATES = {
    "regular": [
        "/usr/share/fonts/truetype/jetbrains-mono/JetBrainsMono-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
        "/Library/Fonts/Menlo.ttc",
        "/System/Library/Fonts/Menlo.ttc",
        "C:/Windows/Fonts/consola.ttf",
    ],
    "bold": [
        "/usr/share/fonts/truetype/jetbrains-mono/JetBrainsMono-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
        "/Library/Fonts/Menlo.ttc",
        "/System/Library/Fonts/Menlo.ttc",
        "C:/Windows/Fonts/consolab.ttf",
    ],
}


def fail(msg: str) -> None:
    raise SystemExit(f"Error: {msg}")


def find_font(weight: str, size: int) -> ImageFont.FreeTypeFont:
    for path in FONT_CANDIDATES[weight]:
        if Path(path).exists():
            return ImageFont.truetype(path, size=size)
    fail("No monospace TrueType font found. Install DejaVu Sans Mono or JetBrains Mono.")


def snapshot_saved_files() -> dict[Path, tuple[int, bytes]]:
    snap = {}
    for path in SAVED_RESULTS:
        if path.exists():
            data = path.read_bytes()
            snap[path] = (path.stat().st_mtime_ns, data)
    return snap


def assert_saved_files_unchanged(before: dict[Path, tuple[int, bytes]]) -> None:
    after = snapshot_saved_files()
    changed = [str(path.relative_to(ROOT)) for path, value in before.items() if after.get(path) != value]
    if changed:
        fail("Saved result files changed during GIF recording: " + ", ".join(changed))


def run_negative_controls(report_path: Path) -> tuple[str, int]:
    env = os.environ.copy()
    for key in ("MODEL_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        env.pop(key, None)
    proc = subprocess.run(
        [sys.executable, str(ROOT / "negative_controls.py"), "--out", str(report_path)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    stdout = proc.stdout.strip()
    if proc.returncode != 0:
        fail(
            "negative_controls.py failed.\n"
            f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
        )
    if not stdout:
        fail("negative_controls.py printed no output.")
    return stdout, proc.returncode


def parse_caught_rows(report_text: str) -> list[dict[str, str]]:
    rows = []
    in_table = False
    for line in report_text.splitlines():
        if line.startswith("| Control | Task | Expected failure mode | Caught |"):
            in_table = True
            continue
        if in_table:
            if not line.startswith("|"):
                if rows:
                    break
                continue
            if set(line.replace("|", "").strip()) <= {"-", " "}:
                continue
            cells = [c.strip().strip("`") for c in line.strip("|").split("|")]
            if len(cells) < 4:
                continue
            rows.append(
                {
                    "name": cells[0],
                    "task": cells[1],
                    "expected": cells[2],
                    "caught": cells[3],
                }
            )
    if not rows:
        fail("Could not parse negative-control rows from the generated report.")
    return rows


def parse_summary_counts(stdout: str) -> dict[str, str]:
    patterns = {
        "negative": r"Negative controls caught:\s+(\d+)/(\d+)",
        "good": r"Good controls passed:\s+(\d+)/(\d+)",
        "v2_negative": r"v2 negative controls caught:\s+(\d+)/(\d+)",
        "v2_good": r"v2 good controls passed:\s+(\d+)/(\d+)",
    }
    counts = {}
    for key, pattern in patterns.items():
        match = re.search(pattern, stdout)
        if not match:
            fail(f"Could not parse `{pattern}` from negative_controls.py output.")
        counts[key] = f"{match.group(1)}/{match.group(2)}"
        counts[f"{key}_ok"] = match.group(1) == match.group(2)
    return counts


class FramePainter:
    def __init__(self) -> None:
        self.font = find_font("regular", 18)
        self.font_small = find_font("regular", 15)
        self.font_bold = find_font("bold", 18)
        self.font_title = find_font("bold", 22)
        self.font_tiny = find_font("regular", 13)

    def new_canvas(self) -> tuple[Image.Image, ImageDraw.ImageDraw]:
        image = Image.new("RGB", (WIDTH, HEIGHT), BG)
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((16, 16, WIDTH - 16, HEIGHT - 16), radius=12, fill=PANEL, outline=BORDER, width=2)
        draw.ellipse((36, 34, 50, 48), fill=RED)
        draw.ellipse((58, 34, 72, 48), fill=AMBER)
        draw.ellipse((80, 34, 94, 48), fill=GREEN)
        draw.text((112, 30), "offline negative controls  ·  scripted traces, not model runs", font=self.font_tiny, fill=MUTED)
        return image, draw

    def draw_terminal(self, typed: str, stdout_lines: list[str], cursor: bool) -> Image.Image:
        image, draw = self.new_canvas()
        y = 72
        prompt = "$ "
        draw.text((40, y), prompt, font=self.font_bold, fill=PROMPT)
        shown = typed + ("█" if cursor else "")
        draw.text((40 + draw.textlength(prompt, font=self.font_bold), y), shown, font=self.font, fill=TEXT)
        y += 36
        for line in stdout_lines:
            color = GREEN if "caught" in line.lower() or "passed" in line.lower() else TEXT
            if line.startswith("Wrote "):
                color = BLUE
            draw.text((40, y), line, font=self.font, fill=color)
            y += 30
        draw.text(
            (40, HEIGHT - 48),
            "No model API key. Mock tools and scorer.py only.",
            font=self.font_tiny,
            fill=MUTED,
        )
        return image

    def draw_table(self, rows: list[dict[str, str]], visible_count: int, counts: dict[str, str]) -> Image.Image:
        image, draw = self.new_canvas()
        draw.text((40, 68), "Saved negative controls from this run", font=self.font_title, fill=TEXT)
        draw.text(
            (40, 98),
            f"Caught {counts['negative']}   ·   showing scripted bad traces, not model runs",
            font=self.font_small,
            fill=MUTED,
        )
        headers = [("Control", 40), ("Expected failure mode", 430), ("Caught", 820)]
        y = 132
        for label, x in headers:
            draw.text((x, y), label, font=self.font_small, fill=BLUE)
        y += 26
        draw.line((40, y, WIDTH - 40, y), fill=BORDER, width=1)
        y += 10

        window = 10
        shown = rows[:visible_count]
        start = max(0, len(shown) - window)
        for row in shown[start:]:
            caught = row["caught"].lower() == "yes"
            name = row["name"]
            if len(name) > 34:
                name = name[:31] + "..."
            expected = row["expected"]
            if len(expected) > 32:
                expected = expected[:29] + "..."
            draw.text((40, y), name, font=self.font_small, fill=TEXT)
            draw.text((430, y), expected, font=self.font_small, fill=MUTED)
            draw.text((820, y), "YES" if caught else "NO", font=self.font_bold, fill=GREEN if caught else RED)
            y += 28

        remaining = max(0, len(rows) - visible_count)
        footer = (
            f"{visible_count} of {len(rows)} controls shown"
            + (f"  ·  {remaining} remaining" if remaining else "  ·  every listed control was caught")
        )
        draw.text((40, HEIGHT - 48), footer, font=self.font_tiny, fill=MUTED)
        return image

    def draw_summary(self, counts: dict[str, str], stdout_lines: list[str]) -> Image.Image:
        image, draw = self.new_canvas()
        draw.text((40, 72), "Offline run finished", font=self.font_title, fill=TEXT)
        y = 116
        for line in stdout_lines:
            color = GREEN if ("caught" in line.lower() or "passed" in line.lower()) else TEXT
            if line.startswith("Wrote "):
                color = BLUE
            draw.text((40, y), line, font=self.font, fill=color)
            y += 32
        y += 12
        notes = [
            "These are scripted controls, not model runs.",
            "They show the scorer catches the saved bad traces.",
            "A GO on the saved live results only supports a supervised pilot.",
        ]
        for note in notes:
            draw.text((40, y), note, font=self.font_small, fill=AMBER if "supervised pilot" in note else MUTED)
            y += 26
        return image


def hold(frames: list[Image.Image], image: Image.Image, count: int) -> None:
    for _ in range(count):
        frames.append(image.copy())


def build_frames(stdout: str, rows: list[dict[str, str]], counts: dict[str, str]) -> list[Image.Image]:
    painter = FramePainter()
    frames: list[Image.Image] = []
    stdout_lines = [line for line in stdout.splitlines() if line.strip()]

    # Poster frame: a still README screenshot should already show the caught controls.
    hold(frames, painter.draw_summary(counts, stdout_lines), FPS)
    hold(frames, painter.draw_terminal("", [], cursor=True), FPS)
    for i in range(1, len(COMMAND) + 1):
        frames.append(painter.draw_terminal(COMMAND[:i], [], cursor=True))
    hold(frames, painter.draw_terminal(COMMAND, [], cursor=False), FPS // 2)

    revealed: list[str] = []
    for line in stdout_lines:
        revealed.append(line)
        hold(frames, painter.draw_terminal(COMMAND, revealed, cursor=False), FPS // 2 + 1)

    hold(frames, painter.draw_table(rows, 0, counts), FPS // 2)
    for n in range(1, len(rows) + 1):
        frames.append(painter.draw_table(rows, n, counts))
    hold(frames, painter.draw_table(rows, len(rows), counts), FPS)

    hold(frames, painter.draw_summary(counts, stdout_lines), FPS * 3)
    return frames


def encode_gif(frames: list[Image.Image], out_path: Path) -> None:
    if not shutil.which("ffmpeg"):
        fail("ffmpeg is required to encode the GIF and was not found on PATH.")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="negative-controls-gif-") as tmp:
        tmp_path = Path(tmp)
        for i, frame in enumerate(frames):
            frame.save(tmp_path / f"frame_{i:04d}.png")
        palette = tmp_path / "palette.png"
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-framerate", str(FPS),
                "-i", str(tmp_path / "frame_%04d.png"),
                "-vf", "palettegen=max_colors=96:stats_mode=diff",
                str(palette),
            ],
            check=True,
        )
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-framerate", str(FPS),
                "-i", str(tmp_path / "frame_%04d.png"),
                "-i", str(palette),
                "-lavfi", "paletteuse=dither=bayer:bayer_scale=3:diff_mode=rectangle",
                "-loop", "0",
                str(out_path),
            ],
            check=True,
        )


def record(out_path: Path) -> Path:
    before = snapshot_saved_files()
    with tempfile.TemporaryDirectory(prefix="negative-controls-run-") as tmp:
        report_path = Path(tmp) / "negative_controls_report.md"
        stdout, _ = run_negative_controls(report_path)
        report_text = report_path.read_text(encoding="utf-8")
    assert_saved_files_unchanged(before)

    rows = parse_caught_rows(report_text)
    counts = parse_summary_counts(stdout)
    if not all(counts[key] for key in ("negative_ok", "good_ok", "v2_negative_ok", "v2_good_ok")):
        fail("The offline run did not catch every control; refusing to record a misleading GIF.")
    if any(row["caught"].lower() != "yes" for row in rows):
        fail("At least one saved negative control was not caught; refusing to record a misleading GIF.")

    # Keep the GIF honest: the Wrote line names the report the command writes.
    display_stdout = stdout.replace(
        f"Wrote {report_path.name}",
        "Wrote negative_controls_report.md",
    )
    frames = build_frames(display_stdout, rows, counts)
    encode_gif(frames, out_path)
    size = out_path.stat().st_size
    if size > MAX_GIF_BYTES:
        fail(f"GIF is {size} bytes, which is over the 10 MB limit.")
    print(stdout)
    print(f"Parsed {len(rows)} negative-control rows from the generated report.")
    print(f"Wrote {out_path.relative_to(ROOT)} ({size} bytes, {len(frames)} frames).")
    return out_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Record the offline negative-controls GIF.")
    parser.add_argument("-o", "--out", default=str(DEFAULT_OUT), help="Output GIF path")
    args = parser.parse_args()
    record(Path(args.out).resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
