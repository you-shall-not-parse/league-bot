import os
import logging
from logging.handlers import RotatingFileHandler
import discord
from discord.ext import commands
from dotenv import load_dotenv
import asyncio
import signal

from fixture_store import initialize as initialize_fixture_store
from league_web.server import running_site

load_dotenv()
TOKEN = os.getenv("LEAGUE_BOT_TOKEN")

# Setup logging (console + file)
logger = logging.getLogger()
logger.setLevel(logging.INFO)
formatter = logging.Formatter('%(asctime)s %(levelname)s %(name)s: %(message)s')

# Console logging
console_handler = logging.StreamHandler()
console_handler.setFormatter(formatter)

# Rotating file logging (.txt) - 5 MB per file, keep 3 backups
log_file_path = os.path.join(os.path.dirname(__file__), 'bot.log.txt')
file_handler = RotatingFileHandler(log_file_path, maxBytes=5 * 1024 * 1024, backupCount=3, encoding='utf-8')
file_handler.setFormatter(formatter)

# Apply handlers
logger.handlers.clear()
logger.addHandler(console_handler)
logger.addHandler(file_handler)

# Intents setup
intents = discord.Intents.default()
intents.members = True
intents.message_content = True  # Needed for on_message and message content in DMs
intents.presences = True  # This is critical for tracking game activity
intents.reactions = True  # Needed for raw reaction events
intents.guild_scheduled_events = True  # Needed for scheduled event create/update/delete listeners
# Command prefix (won't affect slash commands)
bot = commands.Bot(command_prefix="!", intents=intents)

@bot.event
async def on_ready():
    logging.info(f"Logged in as {bot.user} (ID: {bot.user.id})")
    try:
        synced = await bot.tree.sync()
        logging.info(f"Synced {len(synced)} command(s)")
    except Exception as e:
        logging.error(f"Failed to sync commands: {e}")
    logging.info("------")
    print(f"Bot is ready! Logged in as {bot.user} (ID: {bot.user.id})")

# Only process commands in guild channels, NOT in DMs
@bot.event
async def on_message(message):
    if message.author.bot:
        return
    if not isinstance(message.channel, discord.DMChannel):
        await bot.process_commands(message)
    # Do NOT process commands in DMs; your cogs handle DMs

@bot.event
async def on_command_error(ctx, error):
    if isinstance(error, commands.CommandNotFound) and isinstance(ctx.channel, discord.DMChannel):
        return  # Silently ignore CommandNotFound in DMs
    
    # Add logging for other errors
    if isinstance(error, commands.MissingPermissions):
        await ctx.send("You don't have permission to use this command.")
    elif isinstance(error, commands.MissingRequiredArgument):
        await ctx.send(f"Missing required argument: {error.param.name}")
    else:
        logging.error(f"Error in command {ctx.command}: {error}", exc_info=error)

async def main():
    if not TOKEN:
        raise RuntimeError("LEAGUE_BOT_TOKEN is not set in your environment or .env file!")
    initialize_fixture_store()
    async with running_site(os.environ.get("LEAGUE_DATA_DIR")), bot:
        await bot.load_extension("cogs.echo")
        await bot.load_extension("cogs.EmbedManager")
        await bot.load_extension("cogs.eventscalendar")
        await bot.load_extension("cogs.eventorganiser")
        await bot.load_extension("cogs.streamercalendar")
        await bot.load_extension("cogs.scoreboard")
        await bot.load_extension("cogs.league_diary")
        await bot.load_extension("cogs.playeraudit")
        await bot.start(TOKEN)


async def run_service():
    """Let systemd SIGTERM close Discord and HTTP before restarting."""
    loop = asyncio.get_running_loop()
    task = asyncio.current_task()
    installed = False
    try:
        loop.add_signal_handler(signal.SIGTERM, task.cancel)
        installed = True
    except NotImplementedError:
        pass  # Windows does not support asyncio Unix signal handlers.
    try:
        await main()
    except asyncio.CancelledError:
        logging.info("League service stopped (Discord bot and website).")
    finally:
        if installed:
            loop.remove_signal_handler(signal.SIGTERM)


if __name__ == "__main__":
    try:
        asyncio.run(run_service())
    except KeyboardInterrupt:
        print("Bot shut down manually.")
