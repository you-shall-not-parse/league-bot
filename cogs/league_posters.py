"""Text overlays for the supplied Allied Front poster templates."""
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from league_config import SEASON_NUMBER
from league_web.awards import SPECIAL

ROOT = Path(__file__).resolve().parents[1]
FONTS = ROOT / "league_web/static/fonts"
ART = ROOT / "data/Season4image"
COMBAT = ("kills", "deaths", "combat", "support", "best_kills", "kills_per_minute")
RATINGS = ("hscore", "elo", "global_rank", "rank_gain", "elo_gain", "impact")
# Each pair of panels has its own column boundaries and five row centres.
# Measurements use a common 720px-high reference for all three templates.
PAGES = {
    1: ("The Allied Front IV leaderboard-3.png", COMBAT, [
        ((35, 174, 206), (271, 408, 443), [324, 336, 349, 362, 375]),
        ((35, 174, 206), (271, 408, 443), [447, 459, 471, 484, 497]),
        ((35, 174, 206), (271, 408, 443), [570, 583, 596, 608, 621])]),
    2: ("The Allied Front IV standings poster-2.png", RATINGS, [
        ((38, 166, 203), (274, 404, 440), [305, 319, 333, 347, 361]),
        ((38, 166, 203), (274, 404, 440), [435, 448, 461, 474, 487]),
        ((38, 166, 203), (274, 404, 440), [558, 572, 585, 599, 612])]),
    3: ("Allied Front IV specialist awards-1.png", SPECIAL, [
        ((47, 203, 245), (334, 491, 534), [369, 384, 398, 413, 428]),
        ((47, 203, 245), (334, 491, 534), [515, 530, 545, 560, 575])]),
}


def leaders(rows, key):
    candidates = []
    for row in rows:
        value = row.get(key)
        if value is None or (key == "kills_per_minute" and row["matches"] < 3):
            continue
        if (key in SPECIAL or key.endswith("_gain")) and value <= 0:
            continue
        label = f"{value:,.2f}".rstrip("0").rstrip(".") if key != "kills_per_minute" else f"{value:.2f}"
        if key.endswith("_gain"):
            label = "+" + label
        if row.get("coverage", {}).get(key, row["matches"]) < row["matches"]:
            label += "*"
        candidates.append((value if key == "global_rank" else -value, row["name"], label))
    return sorted(candidates, key=lambda x: (x[0], x[1].casefold()))[:5]


def poster(page, title, board):
    filename, keys, panels = PAGES[page]
    with Image.open(ART / filename) as image:
        canvas = image.convert("RGB")
    scale = canvas.height / 720
    body = ImageFont.truetype(str(FONTS / "BarlowCondensed-Bold.ttf"), 54)
    heading = ImageFont.truetype(str(FONTS / "Bangers-Regular.ttf"), 86)
    ink, cream = "#21162c", "#fff1df"

    def write(text, x, y, width, height, *, center=True, font=body, color=ink):
        text = " ".join(text.split())[:80] or "—"
        left, top, right, bottom = font.getbbox(text)
        mask = Image.new("L", (max(1, right-left), max(1, bottom-top)))
        ImageDraw.Draw(mask).text((-left, -top), text, font=font, fill=255)
        factor = height * scale / mask.height
        mask = mask.resize((max(1, round(min(width*scale, mask.width*factor))), round(height*scale)),
                           Image.Resampling.LANCZOS)
        canvas.paste(color, (round(x*scale - mask.width/2 if center else x*scale), round(y*scale-mask.height/2)), mask)

    def ribbon(label, x, y, width, height, bg=ink, fg=cream):
        box = (x-width/2, y-height/2, x+width/2, y+height/2)
        ImageDraw.Draw(canvas).rectangle(tuple(round(n*scale) for n in box), fill=bg)
        write(label, x, y, width-9, height*.70, font=heading, color=fg)

    write(title, 291 if page == 3 else 241, 129, 180 if page == 3 else 141, 13, font=heading)
    season = board.get("season_number", SEASON_NUMBER)
    if season != 4:
        ribbon(f"SEASON {season}", 288 if page == 3 else 242, 110, 105, 16)
    if page == 1 and title.startswith(("Week", "Round", "Season")):
        ribbon(("WEEKLY" if title.startswith("Week") else title.split()[0]) + " LEADERBOARDS", 240, 232, 376, 29)
    if page == 2:
        ribbon("LARGEST KILL ELO INCREASE", 135, 529, 178, 12)
    if page == 3:
        ribbon("COMPETITIVE MATCHES", 286, 284, 318, 17)

    for idx, key in enumerate(keys):
        panel = panels[idx//2]
        start, end, centre = panel[idx % 2]
        entries = leaders(board["rows"], key)
        for i, y in enumerate(panel[2]):
            _, name, score = entries[i] if i < len(entries) else (0, "—", "—")
            height = 10 if page == 3 else 8.4
            write(name, start, y, end-start, height, center=False)
            write(score, centre, y, 61 if page == 3 else 48, height)
    output = BytesIO()
    canvas.save(output, "PNG")
    output.seek(0)
    return output
