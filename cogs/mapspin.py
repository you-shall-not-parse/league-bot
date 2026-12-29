"""Season round draws and the public map reel."""
import random
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from data_paths import data_path
from league_storage import SEASON_KEY, load_state, save_state

DRAW_PATH = data_path(f"round_maps_{SEASON_KEY}")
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


def last_map() -> str | None:
    draws = load_state(DRAW_PATH)
    # Older saves only have numbered rounds.
    latest = max((int(k) for k in draws if k.isdigit()), default=0)
    return draws.get("_last", draws.get(str(latest), {}).get("map"))


def reset_draw(round_no: int) -> None:
    draws = load_state(DRAW_PATH)
    draws.setdefault("_last", last_map())
    draws.pop(str(round_no), None)
    save_state(DRAW_PATH, draws)


def round_draw(round_no: int) -> dict:
    return load_state(DRAW_PATH).get(str(round_no), {})


def save_draw(round_no: int, draw: dict) -> None:
    draws = load_state(DRAW_PATH)
    if str(round_no) not in draws:
        draws["_last"] = draw["map"]
    draws[str(round_no)] = draw
    save_state(DRAW_PATH, draws)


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


def _map_reel(heading: str, omit: str | None = None) -> tuple[str, list[Image.Image]]:
    names = random.sample([name for name in MAP_POOL if name != omit], len(FRAME_MS) + 1)
    return names[-1], _frames(names, heading)


def render_spin(round_no: int, omit: str | None = None) -> tuple[str, BytesIO, BytesIO]:
    name, frames = _map_reel(f"ROUND {round_no}", omit)
    return name, *_encode(frames, [*FRAME_MS, 2000])


MAP_HOLD_MS = 1600


def render_preview(omit: str | None = None) -> tuple[str, str, BytesIO, BytesIO]:
    """Keep both draws in one GIF so a Discord edit can't interrupt the transition."""
    name, frames = _map_reel("TEST", omit)
    choices = MIDPOINTS_BY_MAP[name]
    mids = [random.choice(choices)]
    for _ in FRAME_MS:
        mids.append(random.choice([mid for mid in choices if mid != mids[-1]]))
    frames.extend(_frames(mids, f"TEST   /   {name.upper()}", name))
    return name, mids[-1], *_encode(frames, [*FRAME_MS, MAP_HOLD_MS, *FRAME_MS, 2000])
