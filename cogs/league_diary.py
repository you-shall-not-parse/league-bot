"""Weekly Allied Front awards and on-demand copies."""
import asyncio
from datetime import datetime, timedelta, time
import logging
import os

import discord
from discord import app_commands
from discord.ext import commands, tasks

from cogs.league_posters import poster
from cogs.scoreboard import LEADERBOARD_CHANNEL_ID, _admin_app_command_check
from data_paths import data_path
from league_config import GUILD_ID, ROUND_WINDOWS
from league_storage import SEASON_KEY, load_state, save_state
from league_web import ratings
from league_web.awards import UK, period, sunday
from league_web.data import public_data
from league_web.player_stats import database, leaderboard

CHANNEL = int(os.getenv("LEAGUE_DIARYBOARD_CHANNEL_ID") or LEADERBOARD_CHANNEL_ID)
STATE = data_path("weekly_awards_" + SEASON_KEY)


def report(window=None, *, roster=False):
    fixtures = public_data(fixtures_only=True)
    return leaderboard(None, fixtures, window, roster_only=roster)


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


class LeagueDiary(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.checked = None
        self.next_check = None

    async def cog_load(self):
        self.weekly.start()

    def cog_unload(self):
        self.weekly.cancel()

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
        await interaction.response.defer()
        try:
            board = await asyncio.to_thread(report, window)
            if not board["imported"]:
                return await interaction.edit_original_response(content=f"No confirmed matches imported for {window[0]}.")
            await send_board(interaction.followup.send, window, board, page2, page3)
        except Exception:
            logging.exception("Manual league poster failed")
            await interaction.edit_original_response(content="Could not post the awards. Check the bot log, artwork and attachment permissions.")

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
