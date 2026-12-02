import os
import re
import sqlite3
import time
import asyncio
from collections import defaultdict, deque
from datetime import timedelta

import discord
from discord.ext import commands, tasks
from dotenv import load_dotenv

load_dotenv()
TOKEN = os.getenv("DISCORD_TOKEN", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
DEFAULT_PREFIX = "!"
MUTE_SECONDS = 300

# Detection thresholds (adjustable in source)
FLOOD_COUNT, FLOOD_WINDOW = 6, 5
DUPLICATE_COUNT, DUPLICATE_WINDOW = 3, 10
MENTION_LIMIT = 5
CAPS_MIN_LENGTH, CAPS_RATIO = 12, 0.80
RAID_JOINS, RAID_WINDOW = 8, 20

if not TOKEN or not ADMIN_ID:
    raise RuntimeError("DISCORD_TOKEN and ADMIN_ID must be configured in .env")

intents = discord.Intents.default()
intents.guilds = True
intents.members = True
intents.message_content = True
intents.moderation = True

def current_prefix(bot, message):
    return setting("prefix", DEFAULT_PREFIX)

bot = commands.Bot(command_prefix=current_prefix, intents=intents, help_command=None)
db = sqlite3.connect("spam_guard.db")
db.execute("CREATE TABLE IF NOT EXISTS whitelist (user_id INTEGER PRIMARY KEY)")
db.execute("CREATE TABLE IF NOT EXISTS admins (guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL, PRIMARY KEY(guild_id,user_id))")
db.execute("CREATE TABLE IF NOT EXISTS spam_channels (guild_id INTEGER NOT NULL, channel_id INTEGER NOT NULL, PRIMARY KEY(guild_id,channel_id))")
db.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
db.execute("""CREATE TABLE IF NOT EXISTS warnings (
    id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER, user_id INTEGER,
    moderator_id INTEGER, reason TEXT, created_at INTEGER)""")
db.execute("""CREATE TABLE IF NOT EXISTS lockdown (
    guild_id INTEGER, channel_id INTEGER, previous_value INTEGER,
    PRIMARY KEY(guild_id, channel_id))""")
db.commit()

DEFAULTS = {
    "enabled": "1", "antilink": "1", "antimention": "1", "antiraid": "1",
    "anticaps": "1", "antiflood": "1", "log_channel": "0",
}
def setting(key, default=None):
    if default is None:
        default = DEFAULTS.get(key, "0")
    row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row[0] if row else default

def set_setting(key, value):
    db.execute("INSERT INTO settings(key,value) VALUES(?,?) "
               "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))
    db.commit()

def whitelisted(user_id):
    return db.execute("SELECT 1 FROM whitelist WHERE user_id=?", (user_id,)).fetchone() is not None

def is_admin(user_id, guild_id=None):
    if user_id == ADMIN_ID:
        return True
    if guild_id is None:
        return False
    return db.execute("SELECT 1 FROM admins WHERE guild_id=? AND user_id=?", (guild_id, user_id)).fetchone() is not None

def admin_only():
    async def predicate(ctx):
        return ctx.guild is not None and is_admin(ctx.author.id, ctx.guild.id)
    return commands.check(predicate)

def enabled(key):
    return setting(key) == "1"

def clean_text(text):
    return " ".join(text.lower().split())

def has_link(text):
    return bool(re.search(r"(https?://|www\.|discord\.gg/|discord\.com/invite/)", text, re.I))

async def log_event(guild, text):
    channel_id = int(setting("log_channel", "0"))
    if not channel_id:
        return
    channel = guild.get_channel(channel_id)
    if channel:
        try:
            await channel.send(text[:1900])
        except discord.HTTPException:
            pass

async def timeout_member(member, reason):
    try:
        await member.timeout(timedelta(seconds=MUTE_SECONDS), reason=reason)
        role_id = int(setting(f"spam_role_{member.guild.id}", "0"))
        if role_id:
            role = member.guild.get_role(role_id)
            if role:
                try:
                    await member.add_roles(role, reason="Automatic spam punishment role")
                except (discord.Forbidden, discord.HTTPException):
                    await log_event(member.guild, f"⚠️ Timeout applied, but configured spam role could not be assigned to {member.mention}.")
        await log_event(member.guild, f"🔇 Timeout: {member.mention} (`{member.id}`) — {reason} — 5 minutes")
        return True
    except discord.Forbidden:
        await log_event(member.guild, f"⚠️ Could not timeout {member.mention}: bot role/permissions are insufficient.")
    except discord.HTTPException as exc:
        await log_event(member.guild, f"⚠️ Timeout failed for {member.mention}: {exc}")
    return False

async def remove_message(message, reason):
    try:
        await message.delete()
    except (discord.Forbidden, discord.HTTPException):
        pass
    await log_event(message.guild, f"🛡️ {reason}: {message.author.mention} in {message.channel.mention}")

message_times = defaultdict(deque)
recent_texts = defaultdict(deque)
join_times = defaultdict(deque)
last_action = {}

@tasks.loop(seconds=5)
async def rotate_presence():
    if bot.is_ready():
        rotate_presence.label = "Made By Death" if getattr(rotate_presence, "label", "DragonHost Bot") == "DragonHost Bot" else "DragonHost Bot"
        await bot.change_presence(activity=discord.Game(name=rotate_presence.label))

@bot.event
async def on_ready():
    print(f"Logged in as {bot.user} (ID: {bot.user.id})")
    print("DRAGON SPAM GUARD V2 ready.")
    rotate_presence.label = "DragonHost Bot"
    await bot.change_presence(activity=discord.Game(name="DragonHost Bot"))
    if not rotate_presence.is_running():
        rotate_presence.start()

@bot.event
async def on_member_join(member):
    if not enabled("antiraid") or whitelisted(member.id):
        return
    now = time.time()
    joins = join_times[member.guild.id]
    while joins and now - joins[0] > RAID_WINDOW:
        joins.popleft()
    joins.append(now)
    if len(joins) >= RAID_JOINS:
        await log_event(member.guild,
            f"🚨 **Possible raid detected:** {len(joins)} members joined within {RAID_WINDOW} seconds. "
            "Review new accounts and use `!lockdown` if needed.")
        joins.clear()

@bot.event
async def on_member_remove(member):
    await log_event(member.guild, f"👋 Member left: {member} (`{member.id}`)")

@bot.event
async def on_message_delete(message):
    if message.guild and not message.author.bot:
        content = (message.content or "[no text content]")[:700]
        await log_event(message.guild, f"🗑️ Message deleted by {message.author} in {message.channel.mention}: {content}")

@bot.event
async def on_message(message):
    if message.author.bot or message.guild is None:
        return

    # Commands are processed before protection checks; admin commands remain usable.
    if message.content.startswith(current_prefix(bot, message)):
        await bot.process_commands(message)
        return

    # Admin announcement channel: announcements remain visible in the configured channel.
    # Do not automatically DM members; that would be unsolicited bulk messaging.
    auto_channel_id = int(setting(f"auto_msg_channel_{message.guild.id}", "0"))
    if auto_channel_id and message.channel.id == auto_channel_id and is_admin(message.author.id, message.guild.id):
        try:
            await message.add_reaction("📢")
            await message.reply("Announcement posted in this channel for members who can view it. No DMs were sent.", mention_author=False)
        except discord.HTTPException:
            pass
        return

    if whitelisted(message.author.id):
        return

    monitored = db.execute("SELECT channel_id FROM spam_channels WHERE guild_id=?", (message.guild.id,)).fetchall()
    if monitored and message.channel.id not in {row[0] for row in monitored}:
        await bot.process_commands(message)
        return

    if enabled("enabled"):
        uid = message.author.id
        now = time.time()
        triggered = None

        if enabled("antilink") and has_link(message.content):
            triggered = "Unauthorized link"
            await remove_message(message, triggered)

        if not triggered and enabled("antimention"):
            mentions = len(message.mentions) + message.content.count("@everyone") + message.content.count("@here")
            if mentions >= MENTION_LIMIT or "@everyone" in message.content or "@here" in message.content:
                triggered = "Mass mention"
                await remove_message(message, triggered)

        if not triggered and enabled("anticaps"):
            letters = [c for c in message.content if c.isalpha()]
            if len(letters) >= CAPS_MIN_LENGTH and sum(c.isupper() for c in letters) / len(letters) >= CAPS_RATIO:
                triggered = "Excessive caps"
                await remove_message(message, triggered)

        if not triggered and enabled("antiflood"):
            times = message_times[uid]
            while times and now - times[0] > FLOOD_WINDOW:
                times.popleft()
            times.append(now)

            texts = recent_texts[uid]
            normalized = clean_text(message.content)
            while texts and now - texts[0][0] > DUPLICATE_WINDOW:
                texts.popleft()
            if normalized:
                texts.append((now, normalized))
            duplicates = sum(1 for _, value in texts if value == normalized) if normalized else 0

            if len(times) >= FLOOD_COUNT or duplicates >= DUPLICATE_COUNT:
                triggered = "Message flood/spam"
                await timeout_member(message.author, "Automatic spam detection (5-minute timeout)")
                await log_event(message.guild, f"🚨 Spam detected from {message.author.mention} in {message.channel.mention}")

        if triggered:
            # Repeated policy violations get a 5-minute timeout, subject to Discord role hierarchy.
            key = (message.guild.id, uid)
            if triggered != "Message flood/spam" and now - last_action.get(key, 0) > 30:
                await timeout_member(message.author, triggered)
                last_action[key] = now
            message_times.pop(uid, None)
            recent_texts.pop(uid, None)

    await bot.process_commands(message)

@bot.command(name="g-admin-add")
@admin_only()
async def g_admin_add(ctx, member: discord.Member=None):
    if member is None:
        return await ctx.reply("Usage: `!g-admin-add @user`")
    if member.id == ADMIN_ID:
        return await ctx.reply("The configured main admin already has access.")
    db.execute("INSERT OR IGNORE INTO admins(guild_id,user_id) VALUES(?,?)", (ctx.guild.id, member.id))
    db.commit()
    await ctx.reply(f"✅ {member.mention} added as a bot admin.")

@bot.command(name="g-admin-remove")
@admin_only()
async def g_admin_remove(ctx, member: discord.Member=None):
    if member is None:
        return await ctx.reply("Usage: `!g-admin-remove @user`")
    if member.id == ADMIN_ID:
        return await ctx.reply("❌ The main admin cannot be removed.")
    db.execute("DELETE FROM admins WHERE guild_id=? AND user_id=?", (ctx.guild.id, member.id))
    db.commit()
    await ctx.reply(f"✅ {member.mention} removed from bot admins.")

@bot.command(name="g-admin-list")
@admin_only()
async def g_admin_list(ctx):
    rows = db.execute("SELECT user_id FROM admins WHERE guild_id=? ORDER BY user_id", (ctx.guild.id,)).fetchall()
    names = [f"<@{ADMIN_ID}> — Main Admin"] + [f"<@{row[0]}>" for row in rows]
    await ctx.reply("**Bot admins**\\n" + "\\n".join(names[:50]))

@bot.command(name="g-spam-channel-add")
@admin_only()
async def g_spam_channel_add(ctx, channel: discord.TextChannel=None):
    if channel is None:
        return await ctx.reply("Usage: `!g-spam-channel-add #channel`")
    db.execute("INSERT OR IGNORE INTO spam_channels(guild_id,channel_id) VALUES(?,?)", (ctx.guild.id, channel.id))
    db.commit()
    await ctx.reply(f"✅ Spam monitoring enabled for {channel.mention}. Once any channels are configured, checks run only in those channels.")

@bot.command(name="g-spam-channel-remove")
@admin_only()
async def g_spam_channel_remove(ctx, channel: discord.TextChannel=None):
    if channel is None:
        return await ctx.reply("Usage: `!g-spam-channel-remove #channel`")
    db.execute("DELETE FROM spam_channels WHERE guild_id=? AND channel_id=?", (ctx.guild.id, channel.id))
    db.commit()
    await ctx.reply(f"✅ Removed {channel.mention}. If none remain, spam checks run in all channels.")

@bot.command(name="g-spam-channel-list")
@admin_only()
async def g_spam_channel_list(ctx):
    rows = db.execute("SELECT channel_id FROM spam_channels WHERE guild_id=? ORDER BY channel_id", (ctx.guild.id,)).fetchall()
    await ctx.reply("**Spam monitoring channels**\\n" + ("\\n".join(f"• <#{row[0]}>" for row in rows) if rows else "All channels (default)."))

@bot.command(name="g-spam-role-set")
@admin_only()
async def g_spam_role_set(ctx, role: discord.Role=None):
    if role is None:
        return await ctx.reply("Usage: `!g-spam-role-set @role`")
    if ctx.guild.me and role >= ctx.guild.me.top_role:
        return await ctx.reply("❌ Move the bot's highest role above the selected spam role first.")
    set_setting(f"spam_role_{ctx.guild.id}", role.id)
    await ctx.reply(f"✅ {role.mention} will be assigned whenever the bot successfully times out a spammer.")

@bot.command(name="g-spam-role-clear")
@admin_only()
async def g_spam_role_clear(ctx):
    set_setting(f"spam_role_{ctx.guild.id}", "0")
    await ctx.reply("✅ Custom spam role assignment disabled.")

@bot.command(name="g-set-prefix")
@admin_only()
async def g_set_prefix(ctx, *, prefix=None):
    if not prefix or len(prefix) > 5 or any(ch.isspace() for ch in prefix):
        return await ctx.reply("Usage: `!g-set-prefix ?` (1–5 non-space characters).")
    set_setting("prefix", prefix)
    await ctx.reply(f"✅ Prefix changed to `{prefix}`. Use `{prefix}guard-help` now.")

@bot.command(name="auto-msg-channel")
@admin_only()
async def auto_msg_channel(ctx, action=None, channel: discord.TextChannel=None):
    action = (action or "").lower()
    if action == "set" and channel:
        set_setting(f"auto_msg_channel_{ctx.guild.id}", channel.id)
        return await ctx.reply(f"✅ Announcement channel set to {channel.mention}. Admin posts there will be visible in that channel; no member DMs are sent.")
    if action == "remove":
        set_setting(f"auto_msg_channel_{ctx.guild.id}", "0")
        return await ctx.reply("✅ Admin announcement channel disabled.")
    await ctx.reply("Usage: `!auto-msg-channel set #channel` or `!auto-msg-channel remove`")

@bot.command(name="whitelist")
@admin_only()
async def whitelist_cmd(ctx, action=None, member: discord.Member=None):
    action = (action or "").lower()
    if action == "add" and member:
        db.execute("INSERT OR IGNORE INTO whitelist(user_id) VALUES(?)", (member.id,))
        db.commit()
        await ctx.reply(f"✅ {member.mention} is whitelisted and bypasses protection checks.")
    elif action == "remove" and member:
        db.execute("DELETE FROM whitelist WHERE user_id=?", (member.id,))
        db.commit()
        await ctx.reply(f"✅ {member.mention} removed from whitelist.")
    elif action == "list":
        rows = db.execute("SELECT user_id FROM whitelist ORDER BY user_id").fetchall()
        await ctx.reply("**Whitelist:**\n" + ("\n".join(f"`{r[0]}`" for r in rows[:50]) if rows else "Empty."))
    else:
        await ctx.reply("Usage: `!whitelist add @user` | `!whitelist remove @user` | `!whitelist list`")

@bot.command(name="detect-enable")
@admin_only()
async def detect_enable(ctx):
    set_setting("enabled", "1")
    await ctx.reply("✅ All enabled protection checks are now active.")

@bot.command(name="detect-disable")
@admin_only()
async def detect_disable(ctx):
    set_setting("enabled", "0")
    await ctx.reply("⏸️ All automatic detection is now disabled.")

@bot.command(name="antiraid")
@admin_only()
async def antiraid_cmd(ctx, state=None):
    if state not in ("on", "off"):
        return await ctx.reply("Usage: `!antiraid on/off`")
    set_setting("antiraid", "1" if state == "on" else "0")
    await ctx.reply(f"Anti-raid: **{state.upper()}**")

@bot.command(name="antilink")
@admin_only()
async def antilink_cmd(ctx, state=None):
    if state not in ("on", "off"):
        return await ctx.reply("Usage: `!antilink on/off`")
    set_setting("antilink", "1" if state == "on" else "0")
    await ctx.reply(f"Anti-link: **{state.upper()}**")

@bot.command(name="antimention")
@admin_only()
async def antimention_cmd(ctx, state=None):
    if state not in ("on", "off"):
        return await ctx.reply("Usage: `!antimention on/off`")
    set_setting("antimention", "1" if state == "on" else "0")
    await ctx.reply(f"Anti-mention: **{state.upper()}**")

@bot.command(name="anticaps")
@admin_only()
async def anticaps_cmd(ctx, state=None):
    if state not in ("on", "off"):
        return await ctx.reply("Usage: `!anticaps on/off`")
    set_setting("anticaps", "1" if state == "on" else "0")
    await ctx.reply(f"Anti-caps: **{state.upper()}**")

@bot.command(name="antiflood")
@admin_only()
async def antiflood_cmd(ctx, state=None):
    if state not in ("on", "off"):
        return await ctx.reply("Usage: `!antiflood on/off`")
    set_setting("antiflood", "1" if state == "on" else "0")
    await ctx.reply(f"Anti-flood: **{state.upper()}**")

@bot.command(name="log-channel")
@admin_only()
async def log_channel_cmd(ctx, channel: discord.TextChannel=None):
    if channel is None:
        set_setting("log_channel", "0")
        return await ctx.reply("Moderation logging disabled. Set with `!log-channel #channel`.")
    set_setting("log_channel", str(channel.id))
    await ctx.reply(f"✅ Logs will be sent to {channel.mention}.")

@bot.command(name="warn")
@admin_only()
async def warn_cmd(ctx, member: discord.Member=None, *, reason="No reason provided"):
    if member is None:
        return await ctx.reply("Usage: `!warn @user reason`")
    db.execute("INSERT INTO warnings(guild_id,user_id,moderator_id,reason,created_at) VALUES(?,?,?,?,?)",
               (ctx.guild.id, member.id, ctx.author.id, reason[:500], int(time.time())))
    db.commit()
    count = db.execute("SELECT COUNT(*) FROM warnings WHERE guild_id=? AND user_id=?",
                       (ctx.guild.id, member.id)).fetchone()[0]
    await ctx.reply(f"⚠️ Warned {member.mention}. Total warnings: **{count}**. Reason: {reason[:300]}")
    await log_event(ctx.guild, f"⚠️ Warning: {member.mention} by {ctx.author.mention} — {reason[:300]}")

@bot.command(name="warnings")
@admin_only()
async def warnings_cmd(ctx, member: discord.Member=None):
    if member is None:
        return await ctx.reply("Usage: `!warnings @user`")
    rows = db.execute("SELECT reason,created_at FROM warnings WHERE guild_id=? AND user_id=? ORDER BY id DESC LIMIT 10",
                      (ctx.guild.id, member.id)).fetchall()
    if not rows:
        return await ctx.reply(f"{member.mention} has no warnings.")
    lines = [f"• <t:{created}:R> — {reason}" for reason, created in rows]
    await ctx.reply(f"**Warnings for {member}:**\n" + "\n".join(lines))

@bot.command(name="lockdown")
@admin_only()
async def lockdown_cmd(ctx):
    everyone = ctx.guild.default_role
    changed = 0
    for channel in ctx.guild.text_channels:
        overwrite = channel.overwrites_for(everyone)
        old = overwrite.send_messages
        db.execute("INSERT OR IGNORE INTO lockdown(guild_id,channel_id,previous_value) VALUES(?,?,?)",
                   (ctx.guild.id, channel.id, -1 if old is None else (1 if old else 0)))
        overwrite.send_messages = False
        try:
            await channel.set_permissions(everyone, overwrite=overwrite, reason="Admin requested server lockdown")
            changed += 1
        except (discord.Forbidden, discord.HTTPException):
            pass
    db.commit()
    await ctx.reply(f"🔒 Lockdown applied to {changed} text channels.")

@bot.command(name="unlockdown")
@admin_only()
async def unlockdown_cmd(ctx):
    rows = db.execute("SELECT channel_id,previous_value FROM lockdown WHERE guild_id=?", (ctx.guild.id,)).fetchall()
    restored = 0
    everyone = ctx.guild.default_role
    for channel_id, previous in rows:
        channel = ctx.guild.get_channel(channel_id)
        if channel is None:
            continue
        overwrite = channel.overwrites_for(everyone)
        overwrite.send_messages = None if previous == -1 else bool(previous)
        try:
            await channel.set_permissions(everyone, overwrite=overwrite, reason="Admin requested unlockdown")
            restored += 1
        except (discord.Forbidden, discord.HTTPException):
            pass
    db.execute("DELETE FROM lockdown WHERE guild_id=?", (ctx.guild.id,))
    db.commit()
    await ctx.reply(f"🔓 Lockdown removed; restored {restored} text channels.")

@bot.command(name="dm")
@admin_only()
@commands.cooldown(1, 5, commands.BucketType.user)
async def dm_cmd(ctx, member: discord.User=None, *, message=None):
    if member is None or not message:
        return await ctx.reply("Usage: `!dm @user message`")
    if member.bot:
        return await ctx.reply("❌ This command is for sending a message to a human user.")
    try:
        await member.send(message[:1800])
        await ctx.reply(f"✅ DM sent to {member.mention}.")
        await log_event(ctx.guild, f"✉️ Admin DM sent to {member} (`{member.id}`).")
    except discord.Forbidden:
        await ctx.reply("❌ DM could not be delivered. The user may have DMs disabled.")
    except discord.HTTPException:
        await ctx.reply("❌ Discord could not deliver the DM.")

@bot.command(name="guard-status")
@admin_only()
async def status_cmd(ctx):
    state = "ON" if enabled("enabled") else "OFF"
    lines = [f"Global detection: **{state}**"]
    for key, label in [("antilink","Anti-link"),("antimention","Anti-mention"),("antiraid","Anti-raid"),
                       ("anticaps","Anti-caps"),("antiflood","Anti-flood")]:
        lines.append(f"{label}: **{'ON' if enabled(key) else 'OFF'}**")
    lines.append(f"Log channel: <#{setting('log_channel','0')}> " if setting("log_channel","0") != "0" else "Log channel: **Not set**")
    await ctx.reply("\n".join(lines))

@bot.command(name="guard-help")
@admin_only()
async def help_cmd(ctx):
    await ctx.reply(
        "**DRAGON SPAM GUARD V2 — ADMIN COMMANDS**\n"
        "`!whitelist add @user` / `!whitelist remove @user` / `!whitelist list`\n"
        "`!detect-enable` / `!detect-disable` / `!guard-status`\n"
        "`!antilink on/off` / `!antimention on/off` / `!antiraid on/off`\n"
        "`!anticaps on/off` / `!antiflood on/off`\n"
        "`!log-channel #channel`\n"
        "`!warn @user reason` / `!warnings @user`\n"
        "`!lockdown` / `!unlockdown`\n"
        "`!dm @user message`\n"
        "`!g-admin-add @user` / `!g-admin-remove @user` / `!g-admin-list`\n"
        "`!g-spam-channel-add #channel` / `!g-spam-channel-remove #channel` / `!g-spam-channel-list`\n"
        "`!g-spam-role-set @role` / `!g-spam-role-clear` / `!g-set-prefix ?`\n"
        "`!auto-msg-channel set #channel` / `!auto-msg-channel remove`\n"
        "Admin commands are restricted to the main Admin ID and admins added with `g-admin-add`."
    )

@bot.event
async def on_command_error(ctx, error):
    if isinstance(error, commands.CommandOnCooldown):
        await ctx.reply(f"⏳ Wait {error.retry_after:.1f} seconds before using this again.")
    elif isinstance(error, commands.CheckFailure):
        await ctx.reply("❌ You are not authorized to use this command.")
    elif isinstance(error, (commands.MemberNotFound, commands.UserNotFound)):
        await ctx.reply("❌ User/member not found.")
    elif isinstance(error, commands.MissingRequiredArgument):
        await ctx.reply("❌ Missing argument. Use `!guard-help`.")
    elif isinstance(error, commands.CommandNotFound):
        return
    else:
        print(f"Command error: {error}")
        await ctx.reply("❌ Command failed. Check the VPS console.")

bot.run(TOKEN)
