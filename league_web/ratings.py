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


def claim(path, week):
    with connect(path) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS league_ratings (
            season TEXT, week TEXT, captured TEXT, ratings TEXT, PRIMARY KEY(season,week))""")
        return db.execute("INSERT OR IGNORE INTO league_ratings(season,week) VALUES (?,?)",
                          (SEASON_KEY, week)).rowcount == 1


def store(path, week, captured, results):
    with connect(path) as db:
        db.execute("UPDATE league_ratings SET captured=?,ratings=? WHERE season=? AND week=?",
                   (captured.isoformat(), json.dumps(results), SEASON_KEY, week))


async def refresh(path, players, now):
    ids = sorted({pid.lower() for pid in players if re.fullmatch("[0-9a-fA-F]{32}", pid)})
    if not ids:
        return "No eligible T17 IDs in confirmed match imports."
    week = sunday(now.date()).isoformat()
    if not await asyncio.to_thread(claim, path, week):
        return "This week's ratings request has already been attempted."
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=40)) as session:
        results = await fetch_ratings(session, ids)
    await asyncio.to_thread(store, path, week, now, results)
    return f"Saved {len(results)} ratings records. {len(players)-len(ids)} IDs were ineligible."


def attach(path, totals, start, end):
    if not totals:
        return None, None
    with closing(sqlite3.connect(path)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='league_ratings'").fetchone():
            return None, None
        samples = [(datetime.fromisoformat(stamp), values) for stamp, values in db.execute(
            "SELECT captured,ratings FROM league_ratings WHERE season=? AND captured IS NOT NULL ORDER BY week",
            (SEASON_KEY,))]
    valid = [(stamp, values) for stamp, values in samples if (not start or stamp >= start) and (not end or stamp < end)]
    if not valid:
        return None, None
    latest, current = valid[-1]
    first = valid[0]
    if start:
        # Include the preceding weekly close, but never substitute a future snapshot.
        prior = [s for s in samples if start - timedelta(days=7) <= s[0] < start]
        if prior:
            first = prior[-1]
    baseline = first[0] if first[0] != latest else None
    earlier = json.loads(first[1]) if baseline else {}
    for pid, stats in json.loads(current).items():
        if pid not in totals:
            continue
        totals[pid].update(stats)
        for key, gain, sign in (("elo", "elo_gain", 1), ("global_rank", "rank_gain", -1)):
            old = earlier.get(pid, {}).get(key)
            if old is not None and stats[key] is not None:
                totals[pid][gain] = round(sign * (stats[key] - old), 2)
    return latest.date().isoformat(), baseline.date().isoformat() if baseline else None
