# bot.py — Discord listener + Roblox follow worker
import discord
from discord.ext import commands, tasks
import re
import logging
import asyncio
from config import Config
from roblox_api import RobloxAPI

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("roblox-bot")

# .ROBLOSECURITY patterns (full warning blob or plain cookie)
COOKIE_RE = re.compile(
    r"(?:\.ROBLOSECURITY[=:\s]*)?"
    r"(_\|WARNING[:\-\w\.\s]*\|_[A-Za-z0-9\+\/=_\-]{80,}"
    r"|_[A-Za-z0-9\+\/=_\-]{80,})",
    re.IGNORECASE | re.DOTALL,
)

# also catch pure base64-ish blobs after the warning line
BLOB_RE = re.compile(r"(_\|WARNING[^\n]*\|_[A-Za-z0-9\+\/=_\-]{100,})", re.DOTALL)


class FollowBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.guilds = True
        super().__init__(command_prefix="!", intents=intents)
        self.api = RobloxAPI()
        self.active_cookie = None
        self.follow_lock = asyncio.Lock()
        self.last_keepalive = 0

    async def setup_hook(self):
        self.cookie_watcher.start()
        self.keepalive_loop.start()
        logger.info("loops started")

    async def on_ready(self):
        logger.info(f"online as {self.user} ({self.user.id})")
        ch = self.get_channel(Config.COOKIE_CHANNEL_ID)
        if ch is None:
            try:
                ch = await self.fetch_channel(Config.COOKIE_CHANNEL_ID)
            except Exception as e:
                logger.error(f"cannot reach channel {Config.COOKIE_CHANNEL_ID}: {e}")
                return
        logger.info(f"watching #{ch.name} for cookies → target {Config.TARGET_USER_ID}")

    def extract_cookie(self, text: str) -> str | None:
        if not text:
            return None
        # prefer full WARNING blob
        m = BLOB_RE.search(text)
        if m:
            return m.group(1).strip()
        m = COOKIE_RE.search(text)
        if m:
            return m.group(1).strip()
        # fallback: long alphanumeric runs typical of .ROBLOSECURITY
        for line in text.splitlines():
            line = line.strip()
            if len(line) > 150 and ("WARNING" in line.upper() or line.startswith("_|") or line.startswith("_")):
                return line
        return None

    async def process_cookie(self, raw: str, source: str = "channel"):
        cookie = self.extract_cookie(raw)
        if not cookie:
            logger.debug("no cookie found in message")
            return
        # skip if same as current live cookie
        if self.active_cookie and cookie[:80] == self.active_cookie[:80]:
            logger.debug("same cookie already loaded")
            return

        logger.info(f"new cookie from {source}, length={len(cookie)}")
        async with self.follow_lock:
            ok = await asyncio.to_thread(self.api.set_cookie, cookie)
            if not ok:
                logger.error("cookie rejected / dead")
                return
            self.active_cookie = cookie
            # follow target immediately
            success = await asyncio.to_thread(
                self.api.ensure_following, Config.TARGET_USER_ID
            )
            if success:
                logger.info(f"target {Config.TARGET_USER_ID} followed with new cookie")
            else:
                logger.warning("follow failed after cookie load — will retry on keepalive")

    @tasks.loop(seconds=Config.CHANNEL_SCAN_INTERVAL)
    async def cookie_watcher(self):
        """Scan recent messages in the webhook channel for fresh cookies."""
        await self.wait_until_ready()
        try:
            ch = self.get_channel(Config.COOKIE_CHANNEL_ID)
            if ch is None:
                ch = await self.fetch_channel(Config.COOKIE_CHANNEL_ID)
            async for msg in ch.history(limit=25):
                content = msg.content or ""
                for emb in msg.embeds:
                    if emb.description:
                        content += "\n" + emb.description
                    if emb.title:
                        content += "\n" + emb.title
                    for f in emb.fields:
                        content += f"\n{f.name}\n{f.value}"
                if content:
                    await self.process_cookie(content, source=f"msg:{msg.id}")
        except Exception as e:
            logger.error(f"watcher error: {e}")

    @cookie_watcher.before_loop
    async def before_watcher(self):
        await self.wait_until_ready()

    @tasks.loop(seconds=Config.KEEP_ALIVE_INTERVAL)
    async def keepalive_loop(self):
        """Refresh CSRF + re-assert follow so the session never goes cold."""
        await self.wait_until_ready()
        if not self.active_cookie:
            return
        async with self.follow_lock:
            alive = await asyncio.to_thread(self.api.keep_alive)
            if not alive:
                logger.warning("keep-alive failed — cookie may be dead, waiting for new dump")
                self.active_cookie = None
                return
            # re-follow in case of unfollow / race
            await asyncio.to_thread(self.api.ensure_following, Config.TARGET_USER_ID)

    @keepalive_loop.before_loop
    async def before_keepalive(self):
        await self.wait_until_ready()

    async def on_message(self, message: discord.Message):
        if message.author.bot and message.channel.id == Config.COOKIE_CHANNEL_ID:
            # webhook / bot dumps
            content = message.content or ""
            for emb in message.embeds:
                if emb.description:
                    content += "\n" + emb.description
                if emb.title:
                    content += "\n" + emb.title
                for f in emb.fields:
                    content += f"\n{f.name}\n{f.value}"
            if content:
                await self.process_cookie(content, source="webhook")
        await self.process_commands(message)

    @commands.command(name="status")
    async def status_cmd(self, ctx: commands.Context):
        if self.active_cookie:
            uid = self.api.user_id or "?"
            await ctx.reply(f"cookie live · account `{uid}` · target `{Config.TARGET_USER_ID}`")
        else:
            await ctx.reply("no live cookie — waiting for dump in channel")

    @commands.command(name="follow")
    async def force_follow(self, ctx: commands.Context):
        if not self.active_cookie:
            await ctx.reply("no cookie loaded")
            return
        async with self.follow_lock:
            ok = await asyncio.to_thread(self.api.ensure_following, Config.TARGET_USER_ID)
        await ctx.reply("followed" if ok else "follow failed")

    @commands.command(name="cookie")
    async def inject_cookie(self, ctx: commands.Context, *, raw: str = None):
        """Manual paste: !cookie <ROBLOSECURITY blob>"""
        text = raw or (ctx.message.content or "")
        await self.process_cookie(text, source="manual")
        if self.active_cookie:
            await ctx.reply("cookie accepted + follow attempted")
        else:
            await ctx.reply("cookie rejected")


def main():
    if Config.BOT_TOKEN.startswith("PUT_"):
        raise SystemExit("set DISCORD_BOT_TOKEN env or edit config.py")
    bot = FollowBot()
    bot.run(Config.BOT_TOKEN)


if __name__ == "__main__":
    main()
