"""Animated fixture draws and final result cards."""
import random
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps


MAP_DIR = Path(__file__).resolve().parents[1] / "data" / "maps"
FONT_DIR = Path(__file__).resolve().parents[1] / "league_web" / "static" / "fonts"
PINK = "#FF4785"
PEACH = "#FFAA70"
AQUA = "#36DDE0"
CREAM = "#FFF1DF"
PURPLE = "#160F24"
FRAME_MS = (100, 100, 120, 140, 160, 200, 250, 330, 440, 600, 850, 1200)
# War diary objectives, in sector order.
MIDPOINTS_BY_MAP: dict[str, tuple[str, str, str]] = {
    "Elsenborn Ridge": ("ROAD TO ELSENBORN RIDGE", "DUGOUT TANKS", "CHECKPOINT"),
    "Carentan": ("TRAIN STATION", "TOWN CENTER", "CANAL CROSSING"),
    "Foy": ("WEST BEND", "SOUTHERN EDGE", "DUGOUT BARN"),
    "Hill 400": ("FLAK PITS", "HILL 400", "SOUTHERN APPROACH"),
    "St. Marie Du Mont": ("THE DUGOUT", "AA NETWORK", "PIERRE'S FARM"),
    "Juno Beach": ("GRAYE-SUR-MER", "LA SEULLES RIVER", "MARKET SQUARE"),
    "Utah Beach": ("WN7", "THE CHAPEL", "WN4"),
    "St. Mere Eglise": ("HOSPICE", "SAINTE-MÈRE-ÉGLISE", "CHECKPOINT"),
    "El Alamein": ("VALLEY", "OASIS", "DESERT RAT TRENCHES"),
    "Mortain": ("SOUTHERN APPROACH", "LA PETITE CHAPELLE SAINT-MICHEL", "ABANDONED GERMAN CHECKPOINT"),
    "Smolensk": ("PYATNITSKII OVERPASS", "ZHELYABOVA SQUARE", "84TH BATTALION BRIDGE"),
    "Driel": ("BRICK FACTORY", "RAILWAY BRIDGE", "GARRISON EMPLACEMENTS"),
    "Kursk": ("THE WINDMILLS", "YAMKI", "OLEG'S HOUSE"),
    "Hurtgen Forest": ("THE SIEGFRIED LINE", "THE SCAR", "NORTH PASS"),
    "Remagen": ("ST. SEVERIN CHAPEL", "LUDENDORFF BRIDGE", "BAUERNHOF AM RHEIN"),
    "Omaha Beach": ("WEST VIERVILLE", "VIERVILLE SUR MER", "GARRISON BATTERY"),
    "Kharkov": ("WATER MILL", "ST MARY", "DISTILLERY"),
    "Purple Heart Lane": ("GROULT PILLBOX", "CARENTAN CAUSEWAY", "FLAK POSITION"),
    "Tobruk": ("DESERT RAT CAVES", "CHURCH GROUNDS", "ADMIRALTY HOUSE"),
    "Stalingrad": ("TRAIN STATION", "CARRIAGE DEPOT", "RAILWAY CROSSING"),
}


EXCLUDED = {"Stalingrad", "Driel", "Remagen", "Smolensk", "Tobruk", "El Alamein"}
MAP_POOL = [name for name in MIDPOINTS_BY_MAP if name not in EXCLUDED]


def image_path(name: str) -> Path:
    slug = name.lower().replace(" ", "").replace(".", "")
    return MAP_DIR / f"{slug}-day.webp"


def _frames(names: list[str], heading: str, map_name: str | None = None) -> list[Image.Image]:
    title = ImageFont.truetype(str(FONT_DIR / "Bangers-Regular.ttf"), 58)
    while max(title.getbbox(name.upper())[2] for name in names) > 586:
        title = title.font_variant(size=title.size - 2)
    label = ImageFont.truetype(str(FONT_DIR / "BarlowCondensed-Bold.ttf"), 21)
    caption = ImageFont.truetype(str(FONT_DIR / "Inter.ttf"), 14)
    subject = "MIDPOINT" if map_name else "MAP"
    gradient = ImageOps.colorize(Image.linear_gradient("L").rotate(90), PINK, PEACH)
    frames = []
    for index, name in enumerate(names):
        selected = index == len(names) - 1
        with Image.open(image_path(map_name or name)) as source:
            frame = ImageOps.fit(source.convert("RGB"), (640, 360))
        pen = ImageDraw.Draw(frame, "RGBA")
        pen.polygon([(0, 0), (206, 0), (188, 42), (0, 42)], fill=PURPLE)
        pen.polygon([(206, 0), (214, 0), (196, 42), (188, 42)], fill=PINK)
        pen.text((18, 20), "THE ALLIED FRONT", font=label, fill=CREAM, anchor="lm")
        pen.rectangle((0, 246, 640, 360), fill=(22, 15, 36, 239))
        pen.rectangle((0, 246, 640, 249), fill="#493052")
        pen.rectangle((0, 246, 640 * (index + 1) // len(names), 249), fill=AQUA)
        pen.text((23, 272), heading, font=label, fill=AQUA, anchor="lm")
        status = "SELECTED" if selected else "DRAW"
        pen.text((616, 272), f"{subject} {status}", font=caption, fill=PEACH if selected else CREAM, anchor="rm")

        text = name.upper()
        left, top, right, bottom = title.getbbox(text)
        mask = Image.new("L", (right - left, bottom - top))
        ImageDraw.Draw(mask).text((-left, -top), text, font=title, fill=255)
        pos = (23, 320 - mask.height // 2)
        frame.paste(gradient.resize(mask.size), pos, mask)
        frames.append(frame)
    return frames


def _encode(frames: list[Image.Image], durations: list[int]) -> tuple[BytesIO, BytesIO]:

    animation = BytesIO()
    frames[0].save(animation, "GIF", save_all=True, append_images=frames[1:],
                   duration=durations, optimize=False)
    animation.seek(0)
    result = BytesIO()
    frames[-1].save(result, "PNG")
    result.seek(0)
    return animation, result


MAP_HOLD_MS = 1600
SPIN_SECONDS = (2 * sum(FRAME_MS) + MAP_HOLD_MS) / 1000 + 2


def _assignments(frame, allies, axis, host):
    pen = ImageDraw.Draw(frame, "RGBA")
    label = ImageFont.truetype(str(FONT_DIR / "BarlowCondensed-Bold.ttf"), 17)
    title = ImageFont.truetype(str(FONT_DIR / "BarlowCondensed-Bold.ttf"), 32)
    pen.rectangle((0, 172, 640, 245), fill=(22, 15, 36, 222))
    for i, (role, clan, accent) in enumerate((
        ("ALLIES", allies, AQUA), ("AXIS", axis, PINK), ("SERVER HOST", host, PEACH),
    )):
        x = 107 + i * 213
        if i:
            pen.line((x-107, 182, x-107, 235), fill="#805276", width=2)
        pen.text((x, 189), role, font=label, fill=accent, anchor="mm")
        font = title
        while font.getlength(clan) > 192 and font.size > 12:
            font = font.font_variant(size=font.size-2)
        pen.text((x, 218), clan, font=font, fill=CREAM, anchor="mm")


def render_fixture(heading: str, sides: tuple[str, str, str], excluded=(),
                   fixed: tuple[str, str] | None = None, used_mids=()) -> tuple[str, str, BytesIO, BytesIO]:
    """Finish on the exact frame that will replace the GIF in Discord."""
    pool = [m for m in MAP_POOL if m not in excluded]
    if not pool and not fixed:
        raise ValueError("Both clans' histories leave no eligible map.")
    name = fixed[0] if fixed else random.choice(pool)
    # Short pools may need more than one pass. Keep the winning map uniform.
    names = [name]
    while len(names) <= len(FRAME_MS):
        cycle = random.sample(pool, len(pool)) or [name]
        if len(cycle) > 1 and cycle[0] == names[-1]:
            cycle.reverse()
        names.extend(cycle)
    names = names[:len(FRAME_MS)+1][::-1]
    frames = _frames(names, heading)
    choices = MIDPOINTS_BY_MAP[name]
    mid = fixed[1] if fixed else random.choice([m for m in choices if m not in used_mids] or choices)
    mids = [mid]
    for _ in FRAME_MS:
        mids.append(random.choice([point for point in choices if point != mids[-1]]))
    frames.extend(_frames(mids[::-1], f"{heading}   /   {name.upper()}", name))
    _assignments(frames[-1], *sides)
    return name, mid, *_encode(frames, [*FRAME_MS, MAP_HOLD_MS, *FRAME_MS, 2000])
