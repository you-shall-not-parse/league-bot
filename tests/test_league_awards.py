import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from PIL import Image
from cogs import league_diary as diary
from cogs.league_posters import leaders, poster
from league_storage import connect
from league_web import ratings
from league_web.awards import UK, period, rating
from league_web.player_stats import leaderboard, parse_export, save_import, source_url


class AwardsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / 'league.db'
        self.pid = "abcdef12" * 4
        self.fixture = dict(id="F1", status="confirmed", round=2, stats_url="https://example.org/games/19")
        self.source = source_url(self.fixture["stats_url"])
        self.player = dict(player_id=self.pid.upper(), player="Sample", kills=20, deaths=3,
                           time_seconds=1200, support=200, combat=350, vehicles_destroyed=2, vehicle_kills=9,
                           weapons={"155MM HOWITZER [M114]": 3, "QF 25-Pounder [QF 25-Pounder]": 2,
                                    "122MM HOWITZER [M1938 (M-30)]": 1, "SATCHEL": 1,
                                    "MK2 GRENADE": 2, "GRENADE LAUNCHER": 3, "M1 GARAND": 8})

    def ingest(self):
        result = dict(id=19, start="2026-12-08T20:00:00Z", end="2026-12-08T21:00:00Z", player_stats=[self.player])
        rows, played, breakdown = parse_export(dict(result=result), self.source, extended=True)
        save_import(self.db, self.source, rows, fixture_id="F1", played=played, breakdown=breakdown)

    def board(self, **selection):
        return leaderboard(self.root, [self.fixture], period(**selection))

    def test_import_history_and_privacy(self):
        self.ingest()
        self.ingest()
        save_import(self.db, self.source, error="HTTP 404")
        self.fixture["stats_url"] = None
        board = self.board(month="December 2026")
        self.assertEqual(board["stale"], 1)
        self.assertNotIn(self.pid, json.dumps(board).lower())
        self.assertEqual(board['weapon_kills'],20)
        self.assertEqual(len(board['top_weapons']), 5)
        self.assertEqual(board['top_weapons'][0], dict(name='M1 GARAND',kills=8,leaders=[dict(name='Sample',kills=8)]))
        self.assertIn('first', board['ratings_status'])
        row = board['rows'][0]
        self.assertEqual([row[k] for k in ('artillery_kills','satchel_kills','grenade_kills','vehicles_destroyed','vehicle_kills')],
                         [6, 1, 2, 2, 9])
        self.assertEqual(row['kills_per_minute'], 1)
        self.assertEqual(leaders([row], "kills_per_minute"), [])
        self.assertEqual(self.board(week="07/12/2026")["imported"], 1)
        self.assertEqual(self.board(week="14/12/2026")["imported"], 0)
        self.assertEqual(self.board(round_no=2)["imported"], 1)
        self.assertEqual(self.board(round_no=1)["imported"], 0)
        self.fixture["status"] = "disputed"
        self.assertEqual(self.board(round_no=2)["imported"], 0)

    def test_ratings_history(self):
        self.ingest()
        for d, rank, elo in [(6, 102, 1250), (13, 83, 1285), (20, 89, 1370)]:
            when = datetime(2026, 12, d, 18, 45, tzinfo=UK)
            week = when.date().isoformat()
            self.assertTrue(ratings.claim(self.db, week))
            ratings.store(self.db, week, when, {self.pid: dict(elo=elo, global_rank=rank, hscore=1000+d)})
        board = self.board(week="08/12/2026")
        self.assertEqual(board["baseline"], "2026-12-06")
        self.assertEqual(board['rows'][0]['rank_gain'], 19)
        self.assertEqual(board['rows'][0]['elo_gain'], 35)
        self.assertEqual(board['rows'][0]['hscore_gain'], 7)
        self.assertEqual(self.board(month='Dec 2026')['rows'][0]['elo_gain'], 120)
        self.assertIsNone(rating({"hasSkillRating": False, "winImpact": 31})["impact"])

    async def test_batched_once(self):
        ids = [f"{n:032x}" for n in range(500)]
        session = MagicMock()
        def post(url, *, json, headers, allow_redirects):
            self.assertEqual(url, "https://hllrecords.com/api/balance")
            self.assertFalse(allow_redirects)
            self.assertEqual(headers["X-HLLRecords-Bot-Detection"], "bypass")
            self.assertEqual(headers["User-Agent"], "AlliedFrontLeagueStats/1.0")
            self.assertEqual(headers["Accept"], "application/json")
            self.assertEqual(len(json['rosters']), 5)
            groups = {}
            for name, roster in json['rosters'].items():
                self.assertEqual(len(roster['unknown']), 100)
                groups[name] = {'unknown': [dict(externalId=pid, hasSkillRating=True, overallRating=500)
                                             for pid in reversed(roster['unknown'])]}
            response = MagicMock()
            response.__aenter__.return_value = SimpleNamespace(status=200, json=AsyncMock(return_value={'rosters':groups}))
            return response
        session.post.side_effect = post
        with patch.object(ratings.aiohttp, 'ClientSession') as client:
            client.return_value.__aenter__.return_value = session
            now = datetime(2026, 12, 12, 10, tzinfo=UK)
            await ratings.refresh(self.db, ids + [ids[0], "not-a-t17"], now)
            await ratings.refresh(self.db, ids, now + timedelta(days=1))
            session.post.assert_called_once()

    async def test_failure_consumes_attempt(self):
        now = datetime(2026,12,13,18,45,tzinfo=UK)
        self.ingest()
        with patch.object(ratings, "fetch_ratings", AsyncMock(side_effect=ValueError("HLL Records returned HTTP 403"))) as fetch:
            with self.assertRaises(ValueError):
                await ratings.refresh(self.db, [self.pid], now)
            message = await ratings.refresh(self.db, [self.pid], now)
            self.assertIn("HTTP 403", message)
            self.assertIn("HTTP 403", self.board(month="Dec 2026")["ratings_status"])
            fetch.assert_awaited_once()

    def test_templates(self):
        self.ingest()
        board = self.board(round_no=2)
        for page in (1,2,3):
            with Image.open(poster(page, "Round 2", board)) as art:
                self.assertEqual(art.size, (1122,1402) if page==3 else (1024,1536))

    async def test_download_panel_restart_and_post(self):
        bot = MagicMock()
        channel = bot.get_channel.return_value
        channel.guild.id = diary.GUILD_ID
        message = SimpleNamespace(id=42, edit=AsyncMock())
        channel.send = AsyncMock(return_value=message)
        channel.fetch_message = AsyncMock(return_value=message)
        with patch.object(diary, "PANEL_STATE", self.root / "panel"), patch.object(diary, "database", return_value=self.db):
            for _ in range(2):
                cog = diary.LeagueDiary(bot)
                cog.panel = diary.PosterPanel(diary.poster_seasons())
                await cog.on_ready()
        channel.send.assert_awaited_once()
        channel.fetch_message.assert_awaited_once_with(42)
        message.edit.assert_awaited_once()
        self.assertTrue(cog.panel.is_persistent())
        self.assertEqual(message.edit.call_args.kwargs["embed"].title, "Leaderboard downloads")
        self.assertEqual([item.placeholder for item in cog.panel.children],
                         ["Choose a season", "Choose a month", "Choose a round"])
        interaction = SimpleNamespace(channel_id=diary.DUMP_CHANNEL, guild_id=diary.GUILD_ID,
            user=SimpleNamespace(guild_permissions=SimpleNamespace(administrator=True)),
            response=AsyncMock(), followup=AsyncMock())
        self.assertTrue(await cog.panel.interaction_check(interaction))
        self.ingest()
        interaction.response.is_done = MagicMock(return_value=True)
        cog.panel.season.values.append(cog.panel.season.options[0].value)
        with patch.object(diary, "report", return_value=self.board(round_no=2)):
            await cog.panel.season.callback(interaction)
        interaction.response.edit_message.assert_awaited_once_with(view=cog.panel)
        files = interaction.followup.send.call_args.kwargs["files"]
        self.assertEqual([f.filename for f in files], [f"allied-front-{n}.png" for n in (1,2,3)])
        interaction.channel_id = 1
        self.assertFalse(await cog.panel.interaction_check(interaction))

    async def test_archived_poster_menus(self):
        self.ingest()
        when = datetime(2026, 12, 13, 18, 45, tzinfo=UK)
        ratings.claim(self.db, "2026-12-13")
        ratings.store(self.db, "2026-12-13", when, {self.pid: dict(elo=1200)})
        with connect(self.db) as db:
            db.executescript("""
                CREATE TABLE seasons(season_key,number,starts_on,ends_on);
                INSERT INTO seasons VALUES ('archive',1,'2026-11-01','2026-12-31');
                CREATE TABLE fixtures(fixture_id,season_key,round_no,score_status,agreed_datetime_utc,score_confirmed_at);
                INSERT INTO fixtures VALUES ('F1','archive',8,'confirmed',NULL,NULL);
                INSERT INTO fixtures VALUES ('F2','archive',9,NULL,NULL,NULL);
                INSERT INTO seasons VALUES ('older',0,'2026-01-01','2026-02-28');
                INSERT INTO fixtures VALUES ('F3','older',3,NULL,NULL,NULL);
                UPDATE league_exports SET season='archive';
                UPDATE player_match_stats SET season='archive';
                UPDATE player_stat_imports SET season='archive';
                UPDATE league_ratings SET season='archive';
            """)
        with patch.object(diary, "database", return_value=self.db):
            panel = diary.PosterPanel(diary.poster_seasons())
            self.assertTrue({"archive:r9", "older:r3"} <= {o.value for o in panel.by_round.options})
            for menu in panel.children:
                value = next(o.value for o in menu.options if o.value.startswith("archive:"))
                menu.values.append(value)
                with patch.object(diary, "post_copy") as post:
                    await menu.callback(SimpleNamespace(response=AsyncMock()))
                self.assertEqual(post.call_args.kwargs["season_key"], "archive")
                board = diary.report(post.call_args.args[1], season_key="archive")
                self.assertEqual(board["rows"][0]["kills"], 20)
                self.assertEqual(board["ratings_day"], "2026-12-13")

    async def test_repeat_selection_and_round_pages(self):
        day = datetime.now(UK).date()
        panel = diary.PosterPanel([(f"s{i}", i, day, day, range(1, 11), True) for i in range(6)])
        interaction = SimpleNamespace(response=AsyncMock(), followup=AsyncMock())
        with patch.object(diary, "post_copy") as post:
            for menu in panel.children:
                self.assertEqual(menu.min_values, 0)
                menu.values.append(menu.options[0].value)
                await menu.callback(interaction)
                menu.values.clear()
                await menu.callback(interaction)
                menu.values.append(menu.options[0].value)
                await menu.callback(interaction)
            self.assertEqual(post.await_count, 6)
            self.assertEqual(interaction.response.edit_message.await_count, 9)
            menu = panel.by_round
            seen = set()
            for page in range(3):
                self.assertLessEqual(len(menu.options), 25)
                seen.update(o.value for o in menu.options if not o.value.startswith("page:"))
                if page < 2:
                    menu.values[:] = [f"page:{page+1}"]
                    await menu.callback(interaction)
            self.assertEqual(len(seen), 60)
            self.assertEqual(post.await_count, 6)
            menu.values[:] = ["page:1"]
            await menu.callback(interaction)
            self.assertEqual(menu.options[0].value, "s2:r4")

    async def test_sunday_once_after_restart(self):
        bot = MagicMock()
        bot.get_channel.return_value.guild.id = diary.GUILD_ID
        cog = diary.LeagueDiary(bot)
        cog.refresh = AsyncMock(return_value="Saved")
        now = datetime(2026, 12, 13, 18, 45, tzinfo=UK)
        with patch.object(diary,"STATE",self.root/"issues"), patch.object(diary,"report",return_value={"imported":2}), patch.object(
                diary,"send_board",AsyncMock(return_value=SimpleNamespace(id=42))) as send:
            await cog.tick(now)
            cog.refresh.assert_awaited_once()
            send.assert_not_awaited()
            await cog.tick(now+timedelta(minutes=15))
            await diary.LeagueDiary(bot).tick(now+timedelta(hours=10))
            send.assert_awaited_once()
            self.assertEqual(send.call_args.args[1][0], "Week to 13 Dec 2026")
