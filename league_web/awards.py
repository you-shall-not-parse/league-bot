"""League awards shared by the Discord posters and website."""
import math
import re
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

UK = ZoneInfo("Europe/London")
SCORES = ("combat", "offense", "defense", "support", "vehicles_destroyed", "vehicle_kills")
SPECIAL = ("artillery_kills", "satchel_kills", "grenade_kills", "vehicles_destroyed")
TOTALS = SCORES + SPECIAL[:3]
GRENADE = {"MK2 GRENADE", "MK 2 GRENADE", "MK II GRENADE", "M24 STIELHANDGRANATE",
           "M24 GRENADE", "MILLS BOMB", "NO.82 GRENADE", "NO. 82 GRENADE", "RG-42 GRENADE",
           "RGD-33 GRENADE", "F1 GRENADE", "FRAG GRENADE", "GRENADE"}


def details(player):
    values = {k: player[k] for k in SCORES if type(player.get(k)) is int and player[k] >= 0}
    weapons = player.get("weapons")
    if isinstance(weapons, dict):
        counts = {}
        for label, n in weapons.items():
            if type(n) is int and n > 0 and isinstance(label, str):
                weapon = " ".join(label.upper().split())
                if weapon not in {"", "UNKNOWN", "UNKNOWN WEAPON", "N/A", "NULL", "NONE"}:
                    counts[weapon] = counts.get(weapon, 0) + n
        if counts or player["kills"] == 0:
            values["weapons"] = counts
            values["artillery_kills"] = sum(n for w, n in counts.items() if re.search(
                r"\bHOWITZER\b|\bQF 25[- ]POUNDER\b|^ARTILLERY$", w))
            values["grenade_kills"] = sum(n for w, n in counts.items() if w in GRENADE)
            values["satchel_kills"] = sum(n for w, n in counts.items() if w in {"SATCHEL", "SATCHEL CHARGE"})
    return values


def instant(value):
    if not value:
        return None
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(value, timezone.utc)
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None


def sunday(day):
    return day + timedelta(days=6-day.weekday())


def period(*, month=None, week=None, round_no=None, season=None, now=None):
    """A weekly issue closes at 19:00 London time on its Sunday."""
    from league_config import ROUND_WINDOWS, SEASON_NUMBER
    now = now or datetime.now(UK)
    if sum(v is not None for v in (month, week, round_no, season)) > 1:
        raise ValueError("Select only one of week, month, round or season.")
    if season is not None or round_no is not None:
        if season is not None and season != SEASON_NUMBER:
            raise ValueError(f"Only season {SEASON_NUMBER} is available.")
        if round_no is not None and round_no not in ROUND_WINDOWS:
            raise ValueError("Unknown round.")
        return (f"Round {round_no}" if round_no else f"Season {SEASON_NUMBER}", None, None, round_no)
    if month is not None:
        for fmt in ("%B %Y", "%b %Y", "%Y-%m"):
            try:
                start = datetime.strptime(month.strip(), fmt).replace(tzinfo=UK)
                break
            except ValueError:
                continue
        else:
            raise ValueError("Use a month such as December 2026.")
        return start.strftime("%B %Y"), start, (start + timedelta(days=32)).replace(day=1), None
    if week is not None:
        try:
            day = datetime.strptime(week, "%d/%m/%Y").date()
        except ValueError:
            raise ValueError("Enter a date in the week as DD/MM/YYYY.") from None
    else:
        day = now.date()
    end = datetime.combine(sunday(day), time(19), UK)
    start = end - timedelta(days=7)
    return f"Week to {end:%d %b %Y}", start, end, None


def rating(item):
    def number(key):
        value = item.get(key)
        return value if type(value) in (int, float) and math.isfinite(value) else None
    rated = item.get("hasSkillRating") is True
    score = number("overallRating")
    status = item.get("infantryKillEloStatus")
    rank = number("infantryKillEloRank")
    return dict(hscore=(score if score is not None else number("skillScore")) if rated else None,
                impact=number("winImpact") if rated else None,
                elo=number("infantryKillElo") if status in ("ranked", "calibrating", "inactive") else None,
                global_rank=rank if status == "ranked" and rank and rank > 0 else None)
