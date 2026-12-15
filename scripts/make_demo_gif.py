"""
Build docs/demo.gif: an animated terminal showing a real session of the explorer.

The script runs insights_interactive.py on the synthetic sample data, captures its
real output, and draws it frame by frame. Every number in the GIF comes from the
tool itself, nothing is typed in by hand.

Needs Pillow (a development-only extra; the tool itself has no dependencies):
    pip install pillow
    python scripts/make_demo_gif.py
"""

import os
import re
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
OUT = os.path.join(ROOT, "docs", "demo.gif")

# Menu choices to show, and how long (ms) to hold each result on screen.
CHOICES = [("1", 3500), ("2", 6000), ("7", 4500), ("9", 3500)]

# Look
COLS, ROWS = 92, 24
FONT_SIZE = 16
LINE_H = 21
PAD_X, PAD_TOP, PAD_BOTTOM = 18, 46, 16
BG = (24, 26, 33)
BAR = (40, 43, 54)
COLORS = {
    "text": (205, 211, 222),
    "dim": (120, 128, 145),
    "prompt": (126, 211, 135),
    "head": (102, 204, 255),
    "mover": (255, 203, 107),
    "good": (126, 211, 135),
    "title": (160, 166, 180),
}
DOTS = [(255, 95, 87), (254, 188, 46), (40, 200, 64)]


def load_font(bold=False):
    names = (["consolab.ttf", "DejaVuSansMono-Bold.ttf", "Menlo.ttc"] if bold else
             ["consola.ttf", "DejaVuSansMono.ttf", "Menlo.ttc"])
    dirs = [r"C:\Windows\Fonts", "/usr/share/fonts/truetype/dejavu", "/System/Library/Fonts"]
    for d in dirs:
        for n in names:
            p = os.path.join(d, n)
            if os.path.exists(p):
                return ImageFont.truetype(p, FONT_SIZE)
    return ImageFont.load_default()


FONT, FONT_B = load_font(), load_font(bold=True)
CHAR_W = FONT.getbbox("M" * 10)[2] / 10
W = int(PAD_X * 2 + CHAR_W * COLS)
H = PAD_TOP + LINE_H * ROWS + PAD_BOTTOM


# ---------------------------------------------------------------- capture
def capture():
    """Run the real app with scripted input; return (startup_text, [view_text, ...])."""
    keys = "\n" + "".join(c + "\n" for c, _ in CHOICES) + "q\n"
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    out = subprocess.run([sys.executable, "insights_interactive.py"], input=keys, cwd=ROOT,
                         capture_output=True, text=True, encoding="utf-8", env=env).stdout
    out = out.replace(os.path.join(ROOT, ""), "")          # absolute paths -> relative
    menu = re.compile(r"\n-{13} CS INSIGHT.*?-{20,}\n", re.S)
    menu_text = menu.search(out).group(0).strip("\n")
    parts = menu.sub("\n", out).split("Choose: ")
    startup = parts[0].replace("CSV input: \n", "CSV input: [Enter]\n").rstrip() + "\n\n" + menu_text
    views = [p.strip("\n") for p in parts[1:1 + len(CHOICES)]]
    return startup, views


# ---------------------------------------------------------------- drawing
def style(line):
    s = line.strip()
    if s.startswith("$ ") or s.startswith("Choose:"):
        return "prompt", True
    if s.startswith("===") or s.startswith("-------------"):
        return "head", True
    if s.startswith("Biggest mover"):
        return "mover", True
    if s.startswith("->"):
        return "good", False
    if s.startswith("(n incidents)") or s.startswith("Note:") or set(s) == {"-"}:
        return "dim", False
    return "text", False


def wrap(text):
    """Wrap long lines at word boundaries so nothing runs off the window."""
    out = []
    for line in text.split("\n"):
        while len(line) > COLS:
            cut = line.rfind(" ", 0, COLS)
            cut = cut if cut > 0 else COLS
            out.append(line[:cut])
            line = line[cut:].lstrip()
        out.append(line)
    return out


def frame(lines, cursor=False):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 32], fill=BAR)
    for i, c in enumerate(DOTS):
        d.ellipse([14 + i * 22, 10, 26 + i * 22, 22], fill=c)
    title = "CS Insight Engine - synthetic sample data"
    d.text(((W - FONT.getlength(title)) / 2, 7), title, font=FONT, fill=COLORS["title"])
    visible = lines[-ROWS:]
    for i, line in enumerate(visible):
        color, bold = style(line)
        d.text((PAD_X, PAD_TOP + i * LINE_H), line[:COLS], font=FONT_B if bold else FONT,
               fill=COLORS[color])
    if cursor:
        last = visible[-1] if visible else ""
        x = PAD_X + CHAR_W * len(last[:COLS])
        y = PAD_TOP + (len(visible) - 1) * LINE_H
        d.rectangle([x + 1, y + 2, x + CHAR_W - 1, y + LINE_H - 3], fill=COLORS["text"])
    return img


def make_palette():
    """256-colour palette: a blend ramp from the background to each text colour, so
    anti-aliased text stays smooth after conversion to GIF."""
    pal = []
    targets = list(dict.fromkeys(list(COLORS.values()) + DOTS + [BAR]))
    steps = 256 // len(targets)
    for t in targets:
        for k in range(steps):
            f = k / (steps - 1)
            pal += [round(BG[j] + (t[j] - BG[j]) * f) for j in range(3)]
    pal += [0] * (768 - len(pal))
    p = Image.new("P", (1, 1))
    p.putpalette(pal)
    return p


# ---------------------------------------------------------------- script
def build():
    startup, views = capture()
    frames, durations = [], []

    def add(lines, ms, cursor=False):
        frames.append(frame(lines, cursor))
        durations.append(ms)

    def type_line(screen, prefix, text, per_char=55):
        for i in range(len(text) + 1):
            add(screen + [prefix + text[:i]], per_char, cursor=True)
        add(screen + [prefix + text], 350, cursor=True)

    def reveal(screen, block, per_line=28):
        for i, line in enumerate(block):
            screen.append(line)
            add(screen, per_line if i < len(block) - 1 else 60)

    screen = []
    add(screen + ["$ "], 700, cursor=True)
    type_line(screen, "$ ", "python insights_interactive.py")
    screen.append("$ python insights_interactive.py")
    reveal(screen, wrap(startup))
    add(screen, 2200)

    for (choice, hold), view in zip(CHOICES, views):
        screen = screen + ["Choose: "]
        type_line(screen[:-1], "Choose: ", choice, per_char=250)
        screen = ["Choose: " + choice, ""]
        reveal(screen, wrap(view), per_line=45)
        add(screen, hold)

    pal = make_palette()
    pframes = [f.quantize(palette=pal, dither=Image.Dither.NONE) for f in frames]
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    pframes[0].save(OUT, save_all=True, append_images=pframes[1:], duration=durations,
                    loop=0, optimize=False, disposal=1)
    print(f"Wrote {OUT}  ({len(frames)} frames, {sum(durations) / 1000:.1f}s, "
          f"{os.path.getsize(OUT) // 1024} KB, {W}x{H})")


if __name__ == "__main__":
    build()
