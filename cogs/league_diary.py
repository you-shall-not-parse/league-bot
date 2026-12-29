"""Weekly Allied Front awards and on-demand copies."""
import asyncio
from contextlib import closing
from datetime import date, datetime, timedelta, time
import logging
import os
import sqlite3

import discord
from discord import app_commands
from discord.ext import commands, tasks

from cogs.league_posters import poster
from cogs.scoreboard import LEADERBOARD_CHANNEL_ID, _admin_app_command_check
from data_paths import data_path
from league_config import GUILD_ID, ROUND_WINDOWS, SEASON_NUMBER
from league_storage import SEASON_KEY, load_state, save_state
from league_web import ratings
from league_web.awards import UK, period, sunday
from league_web.data import public_data
from league_web.player_stats import database, leaderboard

CHANNEL = int(os.getenv("LEAGUE_DIARYBOARD_CHANNEL_ID") or LEADERBOARD_CHANNEL_ID)
STATE = data_path("weekly_awards_" + SEASON_KEY)
DUMP_CHANNEL = 1587503028532158474
PANEL_STATE = data_path("league_poster_panel")


def poster_seasons():
    """List all recorded rounds, including fixtures still waiting for stats."""
    active = (SEASON_KEY, SEASON_NUMBER, min(a for a, _ in ROUND_WINDOWS.values()),
              max(b for _, b in ROUND_WINDOWS.values()), sorted(ROUND_WINDOWS), True)
    seasons = [active]
    path = database()
    if not path.exists():
        return seasons
    with closing(sqlite3.connect(path)) as db:
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if {"seasons", "fixtures"} <= tables:
            imported = set()
            if "league_exports" in tables:
                imported = {row[0] for row in db.execute("""
                    SELECT DISTINCT e.season FROM league_exports e JOIN fixtures f
                    ON e.season=f.season_key AND e.fixture_id=f.fixture_id
                    WHERE f.score_status='confirmed'""")}
            for key, number, start, end, rounds in db.execute("""
                    SELECT s.season_key, s.number, s.starts_on, s.ends_on, GROUP_CONCAT(DISTINCT f.round_no)
                    FROM seasons s JOIN fixtures f ON f.season_key=s.season_key
                    WHERE s.season_key<>?
                    GROUP BY s.season_key ORDER BY s.starts_on DESC""", (SEASON_KEY,)):
                seasons.append((key, number, date.fromisoformat(start), date.fromisoformat(end),
                                sorted(map(int, rounds.split(","))), key in imported))
    return seasons


def report(window=None, *, roster=False, season_key=SEASON_KEY):
    if season_key == SEASON_KEY:
        fixtures = public_data(fixtures_only=True)
    else:
        with closing(sqlite3.connect(database())) as db:
            db.row_factory = sqlite3.Row
            fixtures = [dict(row) for row in db.execute("""
                SELECT fixture_id AS id, round_no AS round, score_status AS status,
                       agreed_datetime_utc AS scheduled_at, score_confirmed_at AS confirmed_at
                FROM fixtures WHERE season_key=? AND score_status='confirmed'""", (season_key,))]
    return leaderboard(database().parent, fixtures, window, roster_only=roster, season_key=season_key)


async def send_board(send, window, board, page2=True, page3=True):
    title, _, end, _ = window
    pages = [1] + ([2] if page2 else []) + ([3] if page3 else [])
    lines = [f"**The Allied Front • {title}**",
             f"{board['imported']} of {board['confirmed']} confirmed matches imported. KPM requires three matches.",
             "* Partial total. A dash indicates no qualifying result."]
    if end and end > datetime.now(UK):
        lines.append("Period in progress. Results are provisional.")
    if page2:
        if board["ratings_day"]:
            lines.append(f"Global HLL Records ratings on {board['ratings_day']}." +
                         (f" Gains since {board['baseline']}." if board["baseline"] else " Gains need two snapshots."))
        else:
            lines.append(board.get("ratings_status") or "No ratings snapshot for this period.")
    files = []
    try:
        for page in pages:
            try:
                png = await asyncio.to_thread(poster, page, title, board)
            except (OSError, ValueError):
                if page == 1:
                    raise
                logging.exception("Could not render league poster %s", page)
                lines.append(f"Page {page} could not be rendered.")
                continue
            files.append(discord.File(png, filename=f"allied-front-{page}.png",
                                      description=f"{title} • {('Combat', 'HLL Records', 'Specialists')[page-1]}"))
        return await send(content="\n".join(lines), files=files, allowed_mentions=discord.AllowedMentions.none())
    finally:
        for file in files:
            file.close()


async def post_copy(interaction, window, page2=True, page3=True, *, season_key=SEASON_KEY, number=SEASON_NUMBER):
    # Panel interactions already acknowledged the selection by resetting the menus.
    panel = interaction.response.is_done()
    if not panel:
        await interaction.response.defer(thinking=True)

    async def notify(content):
        if panel:
            return await interaction.followup.send(content, ephemeral=True)
        return await interaction.edit_original_response(content=content)

    try:
        board = await asyncio.to_thread(report, window, season_key=season_key)
        board["season_number"] = number
        if not board["imported"]:
            return await notify(f"No confirmed matches imported for {window[0]}.")
        await send_board(interaction.followup.send, window, board, page2, page3)
    except Exception:
        logging.exception("Manual league poster failed")
        await notify("Could not post the awards. Check the bot log, artwork and attachment permissions.")


class PosterPanel(discord.ui.View):
    def __init__(self, seasons):
        super().__init__(timeout=None)
        self.busy = asyncio.Lock()
        self.choices = {}
        self.round_options = []

        def add(menu, value, label, window):
            if len(menu.options) < 25:
                menu.add_option(label=label, value=value)
                self.choices[value] = (key, number, window)

        for key, number, start, end, rounds, available in seasons:
            title = f"Season {number}"
            for n in rounds:
                label = f"Round {n} · {title}"
                value = f"{key}:r{n}"
                self.round_options.append(discord.SelectOption(label=label, value=value))
                self.choices[value] = (key, number, (label, None, None, n))
            if not available:
                continue
            add(self.season, f"{key}:season", title, (title, None, None, None))
            month = end.replace(day=1)
            while month >= start.replace(day=1) and len(self.month.options) < 25:
                add(self.month, f"{key}:{month:%Y-%m}", f"{month:%B %Y} · {title}",
                    period(month=month.strftime("%Y-%m")))
                month = (month - timedelta(days=1)).replace(day=1)
        self.show_rounds(0)

    def show_rounds(self, page):
        # Reserve space for navigation only once the list exceeds Discord's limit.
        size = 23 if len(self.round_options) > 25 else 25
        start = page * size
        self.by_round.options = self.round_options[start:start + size]
        if page:
            self.by_round.add_option(label="Previous rounds", value=f"page:{page-1}")
        if start + size < len(self.round_options):
            self.by_round.add_option(label="More rounds", value=f"page:{page+1}")

    async def interaction_check(self, interaction):
        if (interaction.guild_id == GUILD_ID and interaction.channel_id == DUMP_CHANNEL
                and (interaction.user.guild_permissions.administrator or _admin_app_command_check(interaction))):
            return True
        await interaction.response.send_message("League admins only in leaderboard-dump.", ephemeral=True)
        return False

    async def generate(self, interaction, select):
        value = select.values[0] if select.values else None
        if value and value.startswith("page:"):
            self.show_rounds(int(value.split(":")[1]))
            return await interaction.response.edit_message(view=self)
        busy = self.busy.locked()
        await interaction.response.edit_message(view=self)
        if not value:
            return
        choice = self.choices.get(value)
        if not choice:
            return await interaction.followup.send("That period is no longer available.", ephemeral=True)
        key, number, window = choice
        if busy or self.busy.locked():
            return await interaction.followup.send("A poster set is already rendering.", ephemeral=True)
        async with self.busy:
            await post_copy(interaction, window, season_key=key, number=number)

    @discord.ui.select(placeholder="Choose a season", custom_id="league:posters:season", row=0, min_values=0)
    async def season(self, interaction, select):
        await self.generate(interaction, select)

    @discord.ui.select(placeholder="Choose a month", custom_id="league:posters:month", row=1, min_values=0)
    async def month(self, interaction, select):
        await self.generate(interaction, select)

    @discord.ui.select(placeholder="Choose a round", custom_id="league:posters:round", row=2, min_values=0)
    async def by_round(self, interaction, select):
        await self.generate(interaction, select)


class LeagueDiary(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.checked = None
        self.next_check = None
        self.panel_lock = asyncio.Lock()

    async def cog_load(self):
        self.panel = PosterPanel(await asyncio.to_thread(poster_seasons))
        self.bot.add_view(self.panel)
        self.weekly.start()

    def cog_unload(self):
        self.panel.stop()
        self.weekly.cancel()

    @commands.Cog.listener()
    async def on_ready(self):
        async with self.panel_lock:
            channel = self.bot.get_channel(DUMP_CHANNEL) or await self.bot.fetch_channel(DUMP_CHANNEL)
            if channel.guild.id != GUILD_ID:
                raise ValueError("Leaderboard dump is outside the league guild")
            embed = discord.Embed(title="Leaderboard downloads", colour=0x36DDE0,
                                  description="Choose a season, month or round from any one menu to post three PNGs here.\n"
                                              "Combat • HLL Records • Specialist Awards")
            message_id = load_state(PANEL_STATE).get("message_id")
            if message_id:
                try:
                    message = await channel.fetch_message(message_id)
                    await message.edit(embed=embed, view=self.panel)
                    return
                except discord.NotFound:
                    pass
            message = await channel.send(embed=embed, view=self.panel)
            save_state(PANEL_STATE, {"message_id": message.id})

    async def refresh(self, now):
        roster = await asyncio.to_thread(report, roster=True)
        return await ratings.refresh(database(), roster, now)

    @tasks.loop(minutes=1)
    async def weekly(self):
        try:
            await self.tick(datetime.now(UK))
        except Exception:
            logging.exception("Weekly leaderboard job failed")

    @weekly.before_loop
    async def ready(self):
        await self.bot.wait_until_ready()

    async def tick(self, now):
        # Catch up Sunday's post for 24 hours after downtime.
        day = now.date() - timedelta(days=(now.weekday() + 1) % 7)
        close = datetime.combine(day, time(19), UK)
        if not close - timedelta(minutes=15) <= now < close + timedelta(days=1):
            return
        key = day.isoformat()
        if self.checked == key or (self.next_check and now < self.next_check):
            return
        self.next_check = min(close, now + timedelta(minutes=5)) if now < close else now + timedelta(minutes=15)
        state = load_state(STATE)
        if key in state:
            self.checked = key
            return
        if now.date() == day and state.get("refresh") != key:
            try:
                await self.refresh(now)
                state["refresh"] = key
                save_state(STATE, state)
            except Exception:
                logging.exception("Weekly HLL Records request failed; using available data")
        if now < close:
            return
        window = period(week=day.strftime("%d/%m/%Y"))
        board = await asyncio.to_thread(report, window)
        if not board["imported"]:
            return
        channel = self.bot.get_channel(CHANNEL) or await self.bot.fetch_channel(CHANNEL)
        if channel.guild.id != GUILD_ID:
            raise ValueError("Leaderboard channel is outside the league guild")
        message = await send_board(channel.send, window, board)
        state[key] = message.id
        save_state(STATE, state)
        self.checked = key

    @app_commands.guilds(discord.Object(id=GUILD_ID))
    @app_commands.guild_only()
    @app_commands.command(name="diaryboard", description="Post league awards here. Defaults to the current week.")
    @app_commands.describe(month="December 2026", week="Any day in the week, DD/MM/YYYY. Week closes Sunday 19:00 UK.",
                           season="Current season number", round_no="One league round",
                           page2="Include HLL Records", page3="Include specialist awards")
    @app_commands.rename(round_no="round")
    @app_commands.choices(round_no=[app_commands.Choice(name=f"Round {n}", value=n) for n in ROUND_WINDOWS])
    async def diaryboard(self, interaction: discord.Interaction, month: str = None, week: str = None,
                         season: int = None, round_no: int = None, page2: bool = True, page3: bool = True):
        if not _admin_app_command_check(interaction) and not interaction.user.guild_permissions.administrator:
            return await interaction.response.send_message("League admins only.", ephemeral=True)
        try:
            window = period(month=month, week=week, season=season, round_no=round_no)
        except ValueError as exc:
            return await interaction.response.send_message(str(exc), ephemeral=True)
        await post_copy(interaction, window, page2, page3)

    @diaryboard.autocomplete("month")
    async def months(self, interaction: discord.Interaction, current: str):
        today = datetime.now(UK).date().replace(day=1)
        choices = []
        for _ in range(24):
            label = today.strftime("%B %Y")
            if all(word in label.casefold() for word in current.casefold().split()):
                choices.append(app_commands.Choice(name=label, value=label))
            today = (today - timedelta(days=1)).replace(day=1)
        return choices

    @app_commands.guilds(discord.Object(id=GUILD_ID))
    @app_commands.guild_only()
    @app_commands.command(name="refreshratings", description="Use this week's one HLL Records refresh now")
    async def refreshratings(self, interaction: discord.Interaction):
        if not _admin_app_command_check(interaction) and not interaction.user.guild_permissions.administrator:
            return await interaction.response.send_message("League admins only.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        now = datetime.now(UK)
        try:
            result = await self.refresh(now)
        except Exception:
            logging.exception("HLL Records refresh failed")
            result = "Ratings refresh failed. Previous snapshots are safe. Check the bot log."
            try:
                result = await asyncio.to_thread(ratings.previous_attempt, database(), sunday(now.date()).isoformat())
            except Exception:
                logging.exception("Could not load the ratings attempt")
        await interaction.edit_original_response(content=result)


async def setup(bot):
    await bot.add_cog(LeagueDiary(bot))
