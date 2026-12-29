"""One HLL Records roster refresh per UK league week, shared by web and Discord."""
import asyncio
from contextlib import closing
from datetime import datetime, timedelta
import json
import re
import sqlite3

import aiohttp

from league_storage import SEASON_KEY, connect
from league_web.awards import rating, sunday

BALANCE_URL = "https://hllrecords.com/api/balance"
BALANCE_HEADERS = {
    "User-Agent": "AlliedFrontLeagueStats/1.0",
    "Accept": "application/json",
    "X-HLLRecords-Bot-Detection": "bypass",
}


async def fetch_ratings(session, ids):
    results = {}
    for offset in range(0, len(ids), 1000):
        if offset:
            await asyncio.sleep(1.1)
        batch = ids[offset:offset+1000]
        groups = {f"group{i//100}": {"unknown": batch[i:i+100], "allies": [], "axis": []}
                  for i in range(0, len(batch), 100)}
        async with session.post(BALANCE_URL, json={"rosters": groups}, allow_redirects=False,
                                headers=BALANCE_HEADERS) as response:
            if response.status != 200:
                raise ValueError(f"HLL Records returned HTTP {response.status}")
            payload = await response.json()
        for key, group in groups.items():
            pending = set(group["unknown"])
            for item in payload["rosters"][key]["unknown"]:
                pid = str(item["externalId"]).lower()
                if pid not in pending or type(item.get("hasSkillRating")) is not bool:
                    raise ValueError("Unexpected HLL Records player data")
                pending.remove(pid)
                results[pid] = rating(item)
            if pending:
                raise ValueError("Incomplete HLL Records response")
    return results


def has_error_column(db):
    return any(row[1] == "error" for row in db.execute("PRAGMA table_info(league_ratings)"))


def claim(path, week):
    with connect(path) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS league_ratings (
            season TEXT, week TEXT, captured TEXT, ratings TEXT, PRIMARY KEY(season,week))""")
        if not has_error_column(db):
            db.execute("ALTER TABLE league_ratings ADD COLUMN error TEXT")
        return db.execute("INSERT OR IGNORE INTO league_ratings(season,week) VALUES (?,?)",
                          (SEASON_KEY, week)).rowcount == 1


def store(path, week, captured, results):
    with connect(path) as db:
        db.execute("UPDATE league_ratings SET captured=?,ratings=? WHERE season=? AND week=?",
                   (captured.isoformat(), json.dumps(results), SEASON_KEY, week))


def previous_attempt(path, week):
    with closing(sqlite3.connect(path)) as db:
        captured, data, error = db.execute("SELECT captured,ratings,error FROM league_ratings WHERE season=? AND week=?",
                                    (SEASON_KEY, week)).fetchone()
    if captured:
        return f"Ratings already saved on {captured[:10]} for {len(json.loads(data))} players."
    reason = error or "The request is running or did not finish."
    return f"No snapshot saved this week. {reason} The weekly request has already been used."


def record_failure(path, week, exc):
    # Never expose raw provider payloads, player IDs or connection details.
    message = str(exc)
    if not re.fullmatch(r"HLL Records returned HTTP \d{3}|Incomplete HLL Records response|Unexpected HLL Records player data", message):
        message = "The ratings request timed out." if isinstance(exc, asyncio.TimeoutError) else "The ratings request or response was invalid."
    with connect(path) as db:
        db.execute("UPDATE league_ratings SET error=? WHERE season=? AND week=? AND captured IS NULL",
                   (message, SEASON_KEY, week))


async def refresh(path, players, now):
    ids = sorted({pid.lower() for pid in players if re.fullmatch("[0-9a-fA-F]{32}", pid)})
    if not ids:
        return "No eligible T17 IDs in confirmed match imports."
    week = sunday(now.date()).isoformat()
    if not await asyncio.to_thread(claim, path, week):
        return await asyncio.to_thread(previous_attempt, path, week)
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=40)) as session:
            results = await fetch_ratings(session, ids)
    except Exception as exc:
        await asyncio.to_thread(record_failure, path, week, exc)
        raise
    await asyncio.to_thread(store, path, week, now, results)
    return f"Saved {len(results)} ratings records. {len(players)-len(ids)} IDs were ineligible."


def attach(path, totals, start, end, *, season_key=SEASON_KEY):
    if not totals:
        return None, None, "No players in the selected period."
    eligible = sum(bool(re.fullmatch("[0-9a-fA-F]{32}", pid)) for pid in totals)
    if not eligible:
        return None, None, "No eligible T17 IDs in these match imports."
    with closing(sqlite3.connect(path)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='league_ratings'").fetchone():
            return None, None, "Waiting for the first HLL Records refresh."
        error_column = "error" if has_error_column(db) else "NULL"
        attempt = db.execute(f"SELECT week,captured,{error_column} FROM league_ratings WHERE season=? ORDER BY week DESC LIMIT 1",
                             (season_key,)).fetchone()
        samples = [(datetime.fromisoformat(stamp), values) for stamp, values in db.execute(
            "SELECT captured,ratings FROM league_ratings WHERE season=? AND captured IS NOT NULL ORDER BY week",
            (season_key,))]
    valid = [(stamp, values) for stamp, values in samples if (not start or stamp >= start) and (not end or stamp < end)]
    pending = f"No result saved for the refresh due {attempt[0]}." if attempt and not attempt[1] else ""
    if pending and attempt[2]:
        pending += " " + attempt[2]
    if not valid:
        if samples:
            return None, None, "No ratings captured in this period. Try the season view."
        return None, None, pending or "Waiting for the first HLL Records refresh."
    latest, current = valid[-1]
    first = valid[0]
    if start:
        # Include the preceding weekly close, but never substitute a future snapshot.
        prior = [s for s in samples if start - timedelta(days=7) <= s[0] < start]
        if prior:
            first = prior[-1]
    baseline = first[0] if first[0] != latest else None
    earlier = json.loads(first[1]) if baseline else {}
    matched = 0
    for pid, stats in json.loads(current).items():
        if pid not in totals:
            continue
        totals[pid].update(stats)
        matched += 1
        for key, gain, sign in (("hscore", "hscore_gain", 1), ("elo", "elo_gain", 1), ("global_rank", "rank_gain", -1)):
            old = earlier.get(pid, {}).get(key)
            if old is not None and stats.get(key) is not None:
                totals[pid][gain] = round(sign * (stats[key] - old), 2)
    status = f"{matched} of {len(totals)} players matched in the ratings snapshot."
    if pending and not end:
        status += " " + pending
    return latest.date().isoformat(), baseline.date().isoformat() if baseline else None, status
