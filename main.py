import os
import io
import re
import json
import time
import random
import asyncio
import discord
from discord.ext import commands
from discord.ui import View
from datetime import datetime, timezone, timedelta
from dotenv import load_dotenv

load_dotenv()

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
DEFAULT_LOG_CHANNEL_ID = int(os.getenv("LOG_CHANNEL_ID"))
TICKET_CATEGORY_ID = int(os.getenv("TICKET_CATEGORY_ID"))
ADMIN_ROLE_ID = int(os.getenv("ADMIN_ROLE_ID"))
YOUR_USER_ID = int(os.getenv("YOUR_USER_ID"))
EXEMPT_ROLE_IDS = [int(x) for x in os.getenv("EXEMPT_ROLE_IDS", "").split(",") if x.strip()]
AUTO_ROLE_ID = int(os.getenv("AUTO_ROLE_ID", "0"))
TICKET_ROLE_ID = int(os.getenv("TICKET_ROLE_ID", "0"))
DATA_FILE = "bot_data.json"
LINK_REGEX = re.compile(r'(https?://[^\s]+|discord\.gg/[^\s]+|discord\.com/invite/[^\s]+)')

LOG_TYPES = ["messages", "members", "voice", "edits", "links", "moderation"]

intents = discord.Intents.all()
bot = commands.Bot(command_prefix="!", intents=intents, help_command=None)

ticket_counter = 1
link_blocker_enabled = {}
log_channels = {}
logged_link_messages = set()
voice_event_cache = {}
voice_audit_usage = {}
protections = {}
mod_room_channel_id = None
spam_cache = {}
bad_words_list = []
secret_users = []

BAD_WORDS_DEFAULT = ["كس", "شرموط", "منيوك", "خرة", "عاهة", "قحبة", "عرص"]

def load_data():
    global link_blocker_enabled, log_channels, protections, bad_words_list, secret_users, mod_room_channel_id
    global welcome_config, xp_data, economy_data, suggestion_config, afk_users, reaction_role_config, level_rewards, shop_items, custom_commands
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            link_blocker_enabled = {int(k): v for k, v in data.get("link_blocker", {}).items()}
            log_channels = {int(k): v for k, v in data.get("log_channels", {}).items()}
            protections = {int(k): v for k, v in data.get("protections", {}).items()}
            bad_words_list = data.get("bad_words", BAD_WORDS_DEFAULT)
            secret_users = data.get("secret_users", [])
            mod_room_channel_id = data.get("mod_room_channel_id")
            welcome_config = {int(k): v for k, v in data.get("welcome", {}).items()}
            xp_data = {int(k): {int(u): v for u, v in users.items()} for k, users in data.get("xp", {}).items()}
            economy_data = {int(k): {int(u): v for u, v in users.items()} for k, users in data.get("economy", {}).items()}
            suggestion_config = {int(k): v for k, v in data.get("suggestions", {}).items()}
            afk_users = {int(k): v for k, v in data.get("afk", {}).items()}
            reaction_role_config = {int(k): v for k, v in data.get("reaction_roles", {}).items()}
            level_rewards = {int(k): {int(l): r for l, r in rewards.items()} for k, rewards in data.get("level_rewards", {}).items()}
            shop_items = data.get("shop", SHOP_DEFAULT)
            custom_commands = {int(k): v for k, v in data.get("custom_commands", {}).items()}
    except (FileNotFoundError, json.JSONDecodeError):
        link_blocker_enabled = {}
        log_channels = {}
        protections = {}
        bad_words_list = BAD_WORDS_DEFAULT
        secret_users = []
        mod_room_channel_id = None
        welcome_config = {}
        xp_data = {}
        economy_data = {}
        suggestion_config = {}
        afk_users = {}
        reaction_role_config = {}
        level_rewards = {}
        shop_items = dict(SHOP_DEFAULT)
        custom_commands = {}

def save_data():
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump({
            "link_blocker": {str(k): v for k, v in link_blocker_enabled.items()},
            "log_channels": {str(k): v for k, v in log_channels.items()},
            "protections": {str(k): v for k, v in protections.items()},
            "bad_words": bad_words_list,
            "secret_users": secret_users,
            "mod_room_channel_id": mod_room_channel_id,
            "welcome": {str(k): v for k, v in welcome_config.items()},
            "xp": {str(k): {str(u): v for u, v in users.items()} for k, users in xp_data.items()},
            "economy": {str(k): {str(u): v for u, v in users.items()} for k, users in economy_data.items()},
            "suggestions": {str(k): v for k, v in suggestion_config.items()},
            "afk": {str(k): v for k, v in afk_users.items()},
            "reaction_roles": {str(k): v for k, v in reaction_role_config.items()},
            "level_rewards": {str(k): {str(l): r for l, r in rewards.items()} for k, rewards in level_rewards.items()},
            "shop": shop_items,
            "custom_commands": {str(k): v for k, v in custom_commands.items()}
        }, f, ensure_ascii=False)

def is_exempt(member):
    if member.id == YOUR_USER_ID or member.guild.owner_id == member.id:
        return True
    return any(r.id in EXEMPT_ROLE_IDS for r in member.roles)

def get_prot(guild_id, key):
    return protections.get(guild_id, {}).get(key, False)

async def get_log_ch(guild_id, log_type="main"):
    config = log_channels.get(guild_id, {})
    if isinstance(config, dict):
        ch_id = config.get(log_type) or config.get("main") or DEFAULT_LOG_CHANNEL_ID
    else:
        ch_id = DEFAULT_LOG_CHANNEL_ID
    if ch_id:
        ch = bot.get_channel(int(ch_id))
        if ch:
            return ch
    return None

async def get_admin(guild, action_type, target_id):
    try:
        async for entry in guild.audit_logs(limit=5, action=action_type):
            if entry.target and entry.target.id == target_id:
                return entry.user
    except discord.Forbidden:
        print(f"[PERMISSIONS ERROR] Turn on 'View Audit Log' for the bot in server: {guild.name}")
    except Exception as e:
        print(f"Unexpected error fetching audit logs: {e}")
    return None

async def safe_send(ch, embed):
    if not ch:
        return
    try:
        await ch.send(embed=embed)
    except discord.Forbidden:
        print(f"[ACCESS ERROR] Grant the bot 'View Channel', 'Send Messages', and 'Embed Links' in #{ch.name}")
    except Exception as e:
        print(f"Unexpected error sending message: {e}")

async def find_voice_move_admin(guild, before_id, after_id, event_time):
    for _ in range(8):
        try:
            async for entry in guild.audit_logs(limit=20, action=discord.AuditLogAction.member_move):
                delta = (entry.created_at - event_time).total_seconds()
                if delta < -10 or delta > 20:
                    continue

                count = int(getattr(getattr(entry, "extra", None), "count", 1) or 1)
                used_count = voice_audit_usage.get(entry.id, 0)
                if used_count >= count:
                    continue

                moved_to = getattr(getattr(entry, "extra", None), "channel", None)
                moved_to_id = getattr(moved_to, "id", None)
                if moved_to_id in (before_id, after_id):
                    voice_audit_usage[entry.id] = used_count + 1
                    return entry.user
        except discord.Forbidden:
            return "غير معروف (يفتقد البوت لصلاحية View Audit Log)"
        except Exception as e:
            print(f"Unexpected error checking voice move audit logs: {e}")

        await asyncio.sleep(0.75)

    return None

@bot.event
async def on_ready():
    print(f'--- [ Z1 Bot Online ] ---')
    print(f'Connected as: {bot.user.name}')
    load_data()
    bot.add_view(TicketView())
    bot.add_view(TicketActions())
    print("Ready")
    for g in bot.guilds:
        for name, cmd in list(bot.tree._global_commands.items()):
            bot.tree.add_command(cmd, guild=discord.Object(id=g.id), override=True)
        try:
            await bot.tree.sync(guild=g)
        except:
            pass

@bot.tree.error
async def on_tree_error(interaction: discord.Interaction, error: discord.app_commands.AppCommandError):
    try:
        print(f"TREE ERROR: {type(error).__name__}: {error}")
        msg = f"❌ {error}"
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)
    except Exception as e:
        print(f"TREE ERROR HANDLER FAILED: {e}")

@bot.event
async def on_command_error(ctx, error):
    try:
        print(f"CMD ERROR: {type(error).__name__}: {error}")
        if ctx.interaction:
            msg = f"❌ {error}"
            if ctx.interaction.response.is_done():
                await ctx.interaction.followup.send(msg, ephemeral=True)
            else:
                await ctx.interaction.response.send_message(msg, ephemeral=True)
    except Exception as e:
        print(f"ERROR HANDLER FAILED: {e}")

@bot.event
async def on_message_edit(before, after):
    if before.author.bot or before.content == after.content:
        return
    guild_id = before.guild.id if before.guild else None
    ch = await get_log_ch(guild_id, "edits")
    if not ch:
        return

    b_content = before.content or "فارغ"
    a_content = after.content or "فارغ"
    if len(b_content) > 500:
        b_content = b_content[:497] + "..."
    if len(a_content) > 500:
        a_content = a_content[:497] + "..."

    embed = discord.Embed(title="📝 تعديل رسالة", color=0x3498DB, timestamp=datetime.now(timezone.utc))
    embed.add_field(name="المرسل:", value=before.author.mention)
    embed.add_field(name="قبل:", value=b_content, inline=False)
    embed.add_field(name="بعد:", value=a_content, inline=False)
    await safe_send(ch, embed)

@bot.event
async def on_message(message):
    if message.author.bot:
        return

    guild_id = message.guild.id if message.guild else None
    if not guild_id:
        await bot.process_commands(message)
        return

    if is_exempt(message.author):
        await bot.process_commands(message)
        return

    # ── نظام AFK ──
    if message.author.id in afk_users:
        afk_users.pop(message.author.id, None)
        await message.channel.send(f"👋 **{message.author.mention}** أهلاً رجعت! تم إلغاء الـAFK.", delete_after=5)
    for mention in message.mentions:
        if mention.id in afk_users:
            reason = afk_users[mention.id]
            await message.channel.send(f"💤 **{mention.display_name}** AFK: {reason}", delete_after=5)

    # ── حماية السبام (رسائل سريعة) ──
    if get_prot(guild_id, "spam"):
        now = time.time()
        user_spam = spam_cache.get(message.author.id, [])
        user_spam = [t for t in user_spam if now - t < 4]
        user_spam.append(now)
        spam_cache[message.author.id] = user_spam
        if len(user_spam) >= 5:
            try:
                await message.delete()
                await message.author.timeout(discord.utils.utcnow() + discord.timedelta(seconds=30), reason="سرعة رسائل مفرطة (سبام)")
                ch = await get_log_ch(guild_id, "members")
                if ch:
                    await safe_send(ch, discord.Embed(title="🚫 سبام", description=f"{message.author.mention} تم كتمه 30 ثانية بسبب السبام", color=0xE74C3C))
            except:
                pass
            await bot.process_commands(message)
            return

    # ── حماية الفلود (نفس الرسالة) ──
    if get_prot(guild_id, "flood"):
        last_msg = spam_cache.get(f"last_{message.author.id}")
        if last_msg and last_msg["content"] == message.content and time.time() - last_msg["time"] < 3:
            try:
                await message.delete()
            except:
                pass
            await bot.process_commands(message)
            return
        spam_cache[f"last_{message.author.id}"] = {"content": message.content, "time": time.time()}

    # ── حماية المنشن الجماعي ──
    if get_prot(guild_id, "mention"):
        if len(message.mentions) >= 4:
            try:
                await message.delete()
                await message.author.timeout(discord.utils.utcnow() + discord.timedelta(minutes=5), reason="منشن جماعي")
                ch = await get_log_ch(guild_id, "members")
                if ch:
                    await safe_send(ch, discord.Embed(title="🚫 منشن جماعي", description=f"{message.author.mention} تم كتمه 5 دقائق بسبب المنشن الجماعي", color=0xE74C3C))
            except:
                pass
            await bot.process_commands(message)
            return

    # ── حماية الكلمات السيئة ──
    if get_prot(guild_id, "badwords"):
        for word in bad_words_list:
            if word in message.content.lower():
                try:
                    await message.delete()
                    ch = await get_log_ch(guild_id, "messages")
                    if ch:
                        await safe_send(ch, discord.Embed(title="🚫 كلمة ممنوعة", description=f"{message.author.mention} كتب كلمة ممنوعة في {message.channel.mention}", color=0xE74C3C))
                except:
                    pass
                await bot.process_commands(message)
                return

    # ── حماية روابط السيرفرات الأخرى ──
    if get_prot(guild_id, "invite"):
        invite_regex = re.compile(r'(discord\.gg/[^\s]+|discord\.com/invite/[^\s]+)')
        if invite_regex.search(message.content):
            try:
                await message.delete()
                ch = await get_log_ch(guild_id, "links")
                if ch:
                    await safe_send(ch, discord.Embed(title="🚫 رابط سيرفر آخر", description=f"{message.author.mention} أرسل رابط سيرفر آخر في {message.channel.mention}", color=0xE74C3C))
            except:
                pass
            await bot.process_commands(message)
            return

    # ── منع الروابط (قديم) ──
    if link_blocker_enabled.get(guild_id, False):
        if LINK_REGEX.search(message.content):
            ch = await get_log_ch(guild_id, "links")
            embed = discord.Embed(title="🔗 رابط محذوف", color=0xFF4444, timestamp=datetime.now(timezone.utc))
            embed.add_field(name="المرسل:", value=message.author.mention)
            embed.add_field(name="القناة:", value=message.channel.mention)
            embed.add_field(name="المحتوى:", value=message.content[:500], inline=False)
            await safe_send(ch, embed)
            logged_link_messages.add(message.id)
            try:
                await message.delete()
            except discord.Forbidden:
                print(f"[PERMISSIONS ERROR] Bot needs 'Manage Messages' permission in #{message.channel.name}")

    # ── نظام XP (ليفل) ──
    if len(message.content) > 3:
        xp_cooldown = spam_cache.get(f"xp_{message.author.id}")
        now = time.time()
        if not xp_cooldown or now - xp_cooldown > 30:
            spam_cache[f"xp_{message.author.id}"] = now
            guild_xp = xp_data.setdefault(guild_id, {})
            user_xp = guild_xp.setdefault(message.author.id, {"xp": 0, "level": 1})
            user_xp["xp"] += random.randint(5, 15)
            xp_needed = user_xp["level"] * 50
            if user_xp["xp"] >= xp_needed:
                user_xp["xp"] -= xp_needed
                user_xp["level"] += 1
                lvl = user_xp["level"]
                rewards = level_rewards.get(guild_id, {})
                if lvl in rewards:
                    role = message.guild.get_role(rewards[lvl])
                    if role:
                        try:
                            await message.author.add_roles(role, reason="مكافأة مستوى")
                        except:
                            pass
                ch = await get_log_ch(guild_id, "members")
                if ch:
                    await safe_send(ch, discord.Embed(title="⬆️ مستوى جديد!", description=f"{message.author.mention} وصل للمستوى **{lvl}**! 🎉", color=0x2ECC71))
            save_data()

    await bot.process_commands(message)

@bot.event
async def on_member_update(before, after):
    guild_id = after.guild.id
    ch = await get_log_ch(guild_id, "members")

    if before.roles != after.roles:
        admin = await get_admin(after.guild, discord.AuditLogAction.member_role_update, after.id)
        admin_text = admin.mention if admin else "غير معروف"

        if len(after.roles) > len(before.roles):
            if admin and admin.id in (YOUR_USER_ID, after.guild.owner_id, bot.user.id):
                pass
            else:
                new_roles = [role for role in after.roles if role not in before.roles]
                for role in new_roles:
                    try:
                        await after.remove_roles(role, reason="حماية: منع إعطاء الرتب لغير المصرح لهم")
                        if ch:
                            embed = discord.Embed(title="🚫 حماية الرتب", color=discord.Color.red(), timestamp=datetime.now(timezone.utc))
                            embed.description = f"المشرف {admin_text} حاول إعطاء رتبة {role.mention} للعضو {after.mention}.\n**تم سحب الرتبة تلقائياً.**"
                            await safe_send(ch, embed)
                    except Exception as e:
                        print(f"Error removing role: {e}")

        added = [r.mention for r in after.roles if r not in before.roles]
        removed = [r.mention for r in before.roles if r not in after.roles]

        if added or removed:
            embed = discord.Embed(title="🎭 تحديث رتب", color=0x9B59B6, timestamp=datetime.now(timezone.utc))
            embed.add_field(name="العضو:", value=after.mention)
            if added:
                embed.add_field(name="✅ أضيفت:", value=", ".join(added))
            if removed:
                embed.add_field(name="❌ سحبت:", value=", ".join(removed))
            embed.add_field(name="بواسطة:", value=admin_text)
            roles_ch = await get_log_ch(guild_id, "roles")
            if roles_ch:
                await safe_send(roles_ch, embed)

    if before.nick != after.nick:
        admin = await get_admin(after.guild, discord.AuditLogAction.member_update, after.id)
        admin_text = admin.mention if admin else "غير معروف"
        embed = discord.Embed(title="👤 تغيير اسم مستعار", color=0xF1C40F, timestamp=datetime.now(timezone.utc))
        embed.add_field(name="العضو:", value=after.mention)
        embed.add_field(name="قبل:", value=before.nick or after.name)
        embed.add_field(name="بعد:", value=after.nick or after.name)
        embed.add_field(name="بواسطة:", value=admin_text)
        await safe_send(ch, embed)

@bot.event
async def on_member_ban(guild, user):
    ch = await get_log_ch(guild.id, "moderation")
    if not ch:
        return
    admin = await get_admin(guild, discord.AuditLogAction.ban, user.id)
    admin_text = admin.mention if admin else "غير معروف"
    embed = discord.Embed(title="🔨 حظر نهائي (BAN)", color=0x000000, timestamp=datetime.now(timezone.utc))
    embed.add_field(name="المحظور:", value=f"{user.name} ({user.id})")
    embed.add_field(name="بواسطة المشرف:", value=admin_text)
    await safe_send(ch, embed)

@bot.event
async def on_member_remove(member):
    ch = await get_log_ch(member.guild.id, "moderation")
    if not ch:
        return

    try:
        async for entry in member.guild.audit_logs(limit=1, action=discord.AuditLogAction.kick):
            if entry.target and entry.target.id == member.id:
                embed = discord.Embed(title="👢 طرد عضو (KICK)", color=0xE67E22, timestamp=datetime.now(timezone.utc))
                embed.add_field(name="المطرود:", value=f"{member.name} ({member.id})", inline=True)
                embed.add_field(name="بواسطة المشرف:", value=entry.user.mention, inline=True)
                reason = entry.reason if entry.reason else "لا يوجد سبب مكتوب"
                embed.add_field(name="السبب:", value=reason, inline=False)
                await safe_send(ch, embed)
                break
    except discord.Forbidden:
        print(f"[PERMISSIONS ERROR] Cannot check kick audit log in {member.guild.name}")

class TicketActions(View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="استلام التذكرة 🙋‍♂️", style=discord.ButtonStyle.blurple, custom_id="claim_ticket")
    async def claim_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        admin_role = interaction.guild.get_role(ADMIN_ROLE_ID)
        if admin_role in interaction.user.roles or interaction.user.guild_permissions.administrator:
            button.disabled = True
            button.label = "تم الاستلام ✅"
            button.style = discord.ButtonStyle.gray
            await interaction.response.edit_message(view=self)
            await interaction.followup.send(f"✅ تمت استلام التذكرة بواسطة المسؤول: {interaction.user.mention}")
        else:
            await interaction.response.send_message("❌ هذا الزر مخصص للمسؤولين فقط!", ephemeral=True)

    @discord.ui.button(label="إغلاق التذكرة 🔒", style=discord.ButtonStyle.red, custom_id="close_ticket_btn")
    async def close_ticket_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("⏳ جاري حفظ السجل وقفل التذكرة...")
        await close_ticket_logic(interaction.channel, interaction.user)

class TicketView(View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="فتح تذكرة 🎫", style=discord.ButtonStyle.green, custom_id="open_ticket")
    async def open_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        global ticket_counter
        guild = interaction.guild
        user = interaction.user

        category = guild.get_channel(TICKET_CATEGORY_ID)

        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            user: discord.PermissionOverwrite(view_channel=True, send_messages=True, attach_files=True),
            guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True)
        }

        admin_role = guild.get_role(ADMIN_ROLE_ID)
        if admin_role:
            overwrites[admin_role] = discord.PermissionOverwrite(view_channel=True, send_messages=True)

        channel_name = f"ticket-{ticket_counter}"
        channel = await guild.create_text_channel(name=channel_name, overwrites=overwrites, category=category)

        # Give ticket role
        if TICKET_ROLE_ID:
            ticket_role = guild.get_role(TICKET_ROLE_ID)
            if ticket_role:
                try:
                    await user.add_roles(ticket_role, reason="فتح تذكرة")
                except:
                    pass

        ticket_counter += 1
        await interaction.response.send_message(f"✅ تم فتح تذكرتك رقم {ticket_counter - 1} في {category.mention}", ephemeral=True)

        embed = discord.Embed(
            title=f"تذكرة رقم #{ticket_counter - 1}",
            description=f"مرحباً {user.mention}، سيتم الرد عليك قريباً من قبل الإدارة.\n\nاستخدم الأزرار أدناه للاستلام أو الإغلاق.",
            color=discord.Color.blue(),
            timestamp=datetime.now(timezone.utc)
        )
        await channel.send(content=f"<@&{ADMIN_ROLE_ID}>", embed=embed, view=TicketActions())

async def close_ticket_logic(channel, closed_by):
    log_content = f"--- سجل تذكرة: {channel.name} ---\nأغلقت بواسطة: {closed_by}\n"
    log_content += f"التاريخ: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')}\n" + "-" * 30 + "\n\n"

    async for message in channel.history(limit=None, oldest_first=True):
        time = message.created_at.strftime('%H:%M:%S')
        log_content += f"[{time}] {message.author}: {message.content}\n"

    file_data = io.BytesIO(log_content.encode('utf-8'))
    log_file = discord.File(file_data, filename=f"log-{channel.name}.txt")

    log_channel = await get_log_ch(channel.guild.id, "tickets")
    if log_channel:
        embed_log = discord.Embed(
            title="📝 تذكرة مغلقة",
            description=f"اسم التذكرة: **{channel.name}**\nالمسؤول: {closed_by.mention}",
            color=discord.Color.red()
        )
        await log_channel.send(content=f"🔔 منشن للإدارة: <@&{ADMIN_ROLE_ID}>", embed=embed_log, file=log_file)

    await channel.delete()

class ModRoomView(View):
    def __init__(self):
        super().__init__(timeout=300)

    @discord.ui.select(
        placeholder="👥 إدارة الأعضاء",
        options=[
            discord.SelectOption(label="👢 طرد عضو", value="kick", description="طرد عضو من السيرفر"),
            discord.SelectOption(label="🔨 حظر عضو", value="ban", description="حظر عضو نهائياً"),
            discord.SelectOption(label="🔇 كتم عضو", value="mute", description="كتم عضو مؤقتاً"),
            discord.SelectOption(label="🔊 فك الكتم", value="unmute", description="فك كتم عضو"),
            discord.SelectOption(label="🔌 فصل من الروم", value="disconnect", description="فصل عضو من الروم الصوتي"),
        ]
    )
    async def select_members(self, interaction: discord.Interaction, select: discord.ui.Select):
        action = select.values[0]
        guide = {
            "kick": "• !kick @عضو <سبب>",
            "ban": "• !ban @عضو <سبب>",
            "mute": "• !timeout @عضو 10m <سبب>",
            "unmute": "• !untimeout @عضو",
            "disconnect": "• !فصل @عضو"
        }
        await interaction.response.send_message(f"✅ **{action}**\n{guide.get(action, '')}", ephemeral=True)

    @discord.ui.select(
        placeholder="🎭 إدارة الرتب",
        options=[
            discord.SelectOption(label="➕ إعطاء رتبة", value="addrole", description="إضافة رتبة لعضو"),
            discord.SelectOption(label="🆔 سحب رتبة", value="removerole", description="سحب رتبة من عضو"),
            discord.SelectOption(label="📝 إنشاء رتبة", value="createrole", description="إنشاء رتبة جديدة"),
            discord.SelectOption(label="🎨 لون الرتبة", value="rolecolor", description="تغيير لون الرتبة"),
            discord.SelectOption(label="📛 تعديل اسم الرتبة", value="renamerole", description="تعديل اسم الرتبة"),
        ]
    )
    async def select_roles(self, interaction: discord.Interaction, select: discord.ui.Select):
        action = select.values[0]
        guide = {
            "addrole": "• !اعطا_رتبة @عضو @رتبه",
            "removerole": "• !سحب_رتبة @عضو @رتبه",
            "createrole": "• !انشاء_رتبة <اسم> <لون>",
            "rolecolor": "• !لون_رتبة @رتبه <hex>",
            "renamerole": "• !اعادة_تسمية_رتبة @رتبه <اسم_جديد>"
        }
        await interaction.response.send_message(f"✅ **{action}**\n{guide.get(action, '')}", ephemeral=True)

    @discord.ui.select(
        placeholder="📁 إدارة الرومات",
        options=[
            discord.SelectOption(label="✏️ تعديل اسم الروم", value="rename", description="تغيير اسم القناة"),
            discord.SelectOption(label="🔒 قفل الروم", value="lock", description="قفل القناة"),
            discord.SelectOption(label="🔓 فتح الروم", value="unlock", description="فتح القناة"),
            discord.SelectOption(label="⏰ الوضع البطيء", value="slowmode", description="تفعيل الوضع البطيء"),
            discord.SelectOption(label="🗑️ حذف الروم", value="delete", description="حذف القناة"),
            discord.SelectOption(label="📝 إنشاء روم", value="create", description="إنشاء قناة جديدة"),
        ]
    )
    async def select_channels(self, interaction: discord.Interaction, select: discord.ui.Select):
        action = select.values[0]
        guide = {
            "rename": "• !تسمية_روم <اسم_جديد>",
            "lock": "• /lock",
            "unlock": "• /unlock",
            "slowmode": "• /slowmode 60",
            "delete": "• !حذف_روم",
            "create": "• !انشاء_روم <اسم>"
        }
        await interaction.response.send_message(f"✅ **{action}**\n{guide.get(action, '')}", ephemeral=True)

    @discord.ui.select(
        placeholder="⚙️ إدارة السيرفر",
        options=[
            discord.SelectOption(label="📝 تعديل اسم السيرفر", value="srvname", description="تغيير اسم السيرفر"),
            discord.SelectOption(label="🖼️ تغيير صورة السيرفر", value="srvicon", description="تغيير أيقونة السيرفر"),
            discord.SelectOption(label="📜 تعديل وصف السيرفر", value="srvdesc", description="تغيير وصف السيرفر"),
            discord.SelectOption(label="🔧 إعدادات庆典", value="srvbanner", description="إعدادات庆典"),
        ]
    )
    async def select_server(self, interaction: discord.Interaction, select: discord.ui.Select):
        action = select.values[0]
        guide = {
            "srvname": "• !اسم_السيرفر <اسم_جديد>",
            "srvicon": "• !صورة_السيرفر <صورة>",
            "srvdesc": "• !وصف_السيرفر <نص>",
            "srvbanner": "• !بانر_السيرفر <رابط>"
        }
        await interaction.response.send_message(f"✅ **{action}**\n{guide.get(action, '')}", ephemeral=True)

@bot.command(name="رتب_ترحيب", aliases=['autorole'])
async def رتب_ترحيب(ctx, role: discord.Role):
    """!رتب_ترحيب @رتبة - تعيين رتبة تلقائية للأعضاء الجدد"""
    g = ctx.guild.id
    w = welcome_config.setdefault(g, {})
    w["role"] = role.id
    save_data()
    await ctx.send(f"✅ تم تعيين {role.mention} كرتبة تلقائية للأعضاء الجدد!")

@bot.command(name="الغاء_رتب_ترحيب", aliases=['remove_autorole'])
async def الغاء_رتب_ترحيب(ctx):
    """!الغاء_رتب_ترحيب - إلغاء الرتبة التلقائية"""
    g = ctx.guild.id
    w = welcome_config.setdefault(g, {})
    if "role" in w:
        w.pop("role", None)
        save_data()
        await ctx.send("✅ تم إلغاء الرتبة التلقائية للأعضاء الجدد!")
    else:
        await ctx.send("❌ ما فيه رتبة تلقائية معينة.")

@bot.command(name="روم_مطبخ", aliases=['modroom'])
async def روم_مطبخ(ctx):
    """!روم_مطبخ - لوحة إدارة سيرفر في الروم الصوتي"""
    if not ctx.author.guild_permissions.administrator:
        await ctx.send("❌ هذا الأمر للمشرفين فقط!")
        return
    embed = discord.Embed(title="🛠️ لوحة الإدارة في الروم", description="اختر الإجراء من القائمة:", color=0x3498DB)
    await ctx.send(embed=embed, view=ModRoomView())

@bot.command(name="روم_مطبخ_setup", aliases=['modroom_setup'])
async def روم_مطبخ_setup(ctx, channel: discord.VoiceChannel):
    """!روم_مطبخ_setup #روم - إعداد روم الإدارة"""
    global mod_room_channel_id
    mod_room_channel_id = channel.id
    save_data()
    embed = discord.Embed(title="✅ تم إعداد روم الإدارة", description=f"الروم: {channel.mention}\nعند الدخول لهذا الروم ستظهر لك قائمة الإدارة.", color=0x2ECC71)
    await ctx.send(embed=embed)

@bot.command(name="فصل", aliases=['disconnect', 'dc'])
@commands.has_permissions(move_members=True)
async def فصل(ctx, member: discord.Member):
    """!فصل @عضو - فصل عضو من الروم الصوتي"""
    if not member.voice or not member.voice.channel:
        await ctx.send("❌ العضو ما في روم صوتي!")
        return
    await member.move_to(None)
    embed = discord.Embed(title="🔌 تم فصل العضو", color=0xE74C3C)
    embed.add_field(name="العضو", value=member.mention)
    embed.add_field(name="بواسطة", value=ctx.author.mention)
    await ctx.send(embed=embed)
    log_ch = await get_log_ch(ctx.guild.id, "moderation")
    if log_ch:
        log_embed = discord.Embed(title="📋 سجل المودراشن - فصل من الروم", color=0xE74C3C, timestamp=datetime.now(timezone.utc))
        log_embed.add_field(name="🔌 فصل", value=member.mention)
        log_embed.add_field(name="بواسطة", value=ctx.author.mention)
        log_embed.set_thumbnail(url=member.display_avatar.url)
        await log_ch.send(embed=log_embed)

@bot.command(name="انشاء_رتبة", aliases=['createrole'])
@commands.has_permissions(manage_roles=True)
async def انشاء_رتبة(ctx, name: str, color: str = None):
    """!انشاء_رتبة <اسم> <لون> - إنشاء رتبة جديدة"""
    try:
        color_int = discord.Color.default() if not color else discord.Color(int(color.replace("#", ""), 16))
    except:
        color_int = discord.Color.default()
    role = await ctx.guild.create_role(name=name, color=color_int)
    embed = discord.Embed(title="✅ تم إنشاء الرتبة", color=0x2ECC71)
    embed.add_field(name="الرتبة", value=role.mention)
    await ctx.send(embed=embed)

@bot.command(name="لون_رتبة", aliases=['rolecolor'])
@commands.has_permissions(manage_roles=True)
async def لون_رتبة(ctx, role: discord.Role, color: str):
    """!لون_رتبة @رتبه <لون> - تغيير لون الرتبة"""
    try:
        color_int = discord.Color(int(color.replace("#", ""), 16))
        await role.edit(color=color_int)
        await ctx.send(f"✅ تم تغيير لون الرتبة {role.mention}")
    except:
        await ctx.send("❌ لون غير صالح! استخدم: #FF0000")

@bot.command(name="اعادة_تسمية_رتبة", aliases=['renamerole'])
@commands.has_permissions(manage_roles=True)
async def اعادة_تسمية_رتبة(ctx, role: discord.Role, *, new_name: str):
    """!اعادة_تسمية_رتبة @رتبه <اسم_جديد> - إعادة تسمية رتبة"""
    await role.edit(name=new_name)
    await ctx.send(f"✅ تم إعادة تسمية الرتبة إلى: {new_name}")

@bot.command(name="تسمية_روم", aliases=['renamechannel'])
@commands.has_permissions(manage_channels=True)
async def تسمية_روم(ctx, *, name: str):
    """!تسمية_روم <اسم_جديد> - إعادة تسمية الروم الحالي"""
    await ctx.channel.edit(name=name)
    await ctx.send(f"✅ تم تغيير اسم الروم إلى: {name}")

@bot.command(name="حذف_روم", aliases=['deletechannel'])
@commands.has_permissions(manage_channels=True)
async def حذف_روم(ctx):
    """!حذف_روم - حذف الروم الحالي"""
    await ctx.channel.delete()
    await ctx.send("✅ تم حذف الروم!")

@bot.command(name="حذف_روم_صوتي", aliases=['delete_voice'])
@commands.has_permissions(manage_channels=True)
async def حذف_روم_صوتي(ctx, *, name: str):
    """!حذف_روم_صوتي <اسم> - حذف روم صوتي محدد"""
    channel = discord.utils.get(ctx.guild.voice_channels, name=name)
    if not channel:
        await ctx.send(f"❌ ماFound روم صوتي باسم: {name}")
        return
    await channel.delete()
    await ctx.send(f"✅ تم حذف الروم الصوتي: {name}")

@bot.command(name="حذف_تيم", aliases=['delete_category', 'حذف_فئة'])
@commands.has_permissions(manage_channels=True)
async def حذف_تيم(ctx, *, name: str):
    """!حذف_تيم <اسم> - حذف التيم وكل الرومات بداخله"""
    category = discord.utils.get(ctx.guild.categories, name=name)
    if not category:
        await ctx.send(f"❌ ما Found تيم باسم: {name}")
        return

    channels = category.channels
    for channel in channels:
        await channel.delete()
    await category.delete()
    await ctx.send(f"✅ تم حذف التيم: {name} مع {len(channels)} روم")

@bot.command(name="انشاء_روم", aliases=['createchannel'])
@commands.has_permissions(manage_channels=True)
async def انشاء_روم(ctx, name: str, typ: str = "text"):
    """!انشاء_روم <اسم> <type> - إنشاء روم جديد"""
    if typ in ["voice", "v", "صوتي"]:
        channel = await ctx.guild.create_voice_channel(name)
    else:
        channel = await ctx.guild.create_text_channel(name)
    await ctx.send(f"✅ تم إنشاء {channel.mention}")

@bot.command(name="اسم_السيرفر", aliases=['servername'])
@commands.has_permissions(manage_guild=True)
async def اسم_السيرفر(ctx, *, name: str):
    """!اسم_السيرفر <اسم_جديد> - تغيير اسم السيرفر"""
    await ctx.guild.edit(name=name)
    await ctx.send(f"✅ تم تغيير اسم السيرفر إلى: {name}")

@bot.command(name="وصف_السيرفر", aliases=['serverdesc'])
@commands.has_permissions(manage_guild=True)
async def وصف_السيرفر(ctx, *, description: str):
    """!وصف_السيرفر <وصف> - تغيير وصف السيرفر"""
    await ctx.guild.edit(description=description)
    await ctx.send(f"✅ تم تغيير وصف السيرفر!")

@bot.command(name="صورة_السيرفر", aliases=['servericon'])
@commands.has_permissions(manage_guild=True)
async def صورة_السيرفر(ctx):
    """!صورة_السيرفر - تغيير صورة السيرفر"""
    if not ctx.message.attachments:
        await ctx.send("❌ أرفق صورة!")
        return
    img = ctx.message.attachments[0]
    try:
        await ctx.guild.edit(icon=img.read())
        await ctx.send("✅ تم تغيير صورة السيرفر!")
    except:
        await ctx.send("❌ فشل تغيير الصورة!")

@bot.command()
async def setup(ctx):
    embed = discord.Embed(
        title="📋 مركز التذاكر - Support Ticket",
        description="**طبق** ✅\n\n**كيف اقدر اساعدك؟**\nسكون المسوولين متواجدين في اقرب وقت\n\n<@1506433133002883202>",
        color=discord.Color.green()
    )
    await ctx.send(embed=embed, view=TicketView())

@bot.tree.command(name="linkblocker", description="تشغيل/إيقاف منع الروابط في السيرفر")
@discord.app_commands.describe(action="اختر الإجراء")
@discord.app_commands.choices(action=[
    discord.app_commands.Choice(name="تشغيل ✅", value="on"),
    discord.app_commands.Choice(name="إيقاف ❌", value="off"),
    discord.app_commands.Choice(name="الحالة ℹ️", value="status"),
])
async def linkblocker(interaction: discord.Interaction, action: str):
    if not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message("❌ هذا الأمر مخصص للمشرفين فقط!", ephemeral=True)
        return

    guild_id = interaction.guild_id
    if action == "on":
        link_blocker_enabled[guild_id] = True
        save_data()
        await interaction.response.send_message("✅ **تم تشغيل منع الروابط** - أي رابط بيتم حذفه تلقائياً.", ephemeral=False)
    elif action == "off":
        link_blocker_enabled[guild_id] = False
        save_data()
        await interaction.response.send_message("✅ **تم إيقاف منع الروابط** - تقدر ترسل روابط بحرية.", ephemeral=False)
    elif action == "status":
        status = "🟢 **شغال**" if link_blocker_enabled.get(guild_id, False) else "🔴 **موقف**"
        await interaction.response.send_message(f"حالة منع الروابط: {status}", ephemeral=True)

async def send_voice_debug(interaction: discord.Interaction):
    if not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message("❌ هذا الأمر مخصص للإداريين فقط!", ephemeral=True)
        return

    lines = []
    try:
        async for entry in interaction.guild.audit_logs(limit=8, action=discord.AuditLogAction.member_move):
            age = abs((datetime.now(timezone.utc) - entry.created_at).total_seconds())
            moved_to = getattr(getattr(entry, "extra", None), "channel", None)
            moved_to_name = getattr(moved_to, "name", "غير معروف")
            moved_to_id = getattr(moved_to, "id", "غير معروف")
            count = getattr(getattr(entry, "extra", None), "count", "?")
            used = voice_audit_usage.get(entry.id, 0)
            lines.append(f"{entry.user} | age={age:.1f}s | channel={moved_to_name} ({moved_to_id}) | count={count} | used={used}/{count}")
    except discord.Forbidden:
        await interaction.response.send_message("❌ البوت لا يملك صلاحية View Audit Log", ephemeral=True)
        return

    if not lines:
        lines.append("لا يوجد member_move حديث في Audit Log.")

    await interaction.response.send_message("```\n" + "\n".join(lines)[:1800] + "\n```", ephemeral=True)

@bot.tree.command(name="voice_debug", description="عرض آخر سجلات سحب الأعضاء من Audit Log")
async def voice_debug(interaction: discord.Interaction):
    await send_voice_debug(interaction)

@bot.tree.command(name="تشخيص", description="عرض آخر سجلات سحب الأعضاء من Audit Log")
async def voice_debug_ar(interaction: discord.Interaction):
    await send_voice_debug(interaction)

@bot.command(name="تحديث", aliases=["restart", "update"])
async def update_bot_prefix(ctx):
    if ctx.author.id != YOUR_USER_ID:
        await ctx.send("❌ هذا الأمر مخصص لمالك البوت فقط!")
        return
    await ctx.send("♻️ **جاري إعادة تشغيل البوت...**")
    await bot.close()

@bot.tree.command(name="تحديث", description="إعادة تشغيل البوت وتحديثه")
async def update_bot(interaction: discord.Interaction):
    if interaction.user.id != YOUR_USER_ID:
        await interaction.response.send_message("❌ هذا الأمر مخصص لمالك البوت فقط!", ephemeral=True)
        return
    await interaction.response.send_message("♻️ **جاري إعادة تشغيل البوت...**")
    await bot.close()

# ════════════════════════════════════════
# أمر اللوق (إنشاء رومات اللوق تلقائياً)
# ════════════════════════════════════════

LOG_CATEGORY_NAME = "📋 LOG"

@bot.hybrid_group(name="log", invoke_without_command=True)
async def log(ctx):
    """!log setup - إعداد رومات اللوق تلقائياً"""
    embed = discord.Embed(
        title="📋 نظام اللوق",
        description="الأوامر المتاحة:",
        color=0x3498DB
    )
    embed.add_field(name="`!log setup`", value="ينشئ رومات لوق لكل الأحداث تلقائياً", inline=False)
    embed.add_field(name="`!log reset`", value="حذف وإعادة إنشاء رومات اللوق", inline=False)
    embed.add_field(name="`!log set #channel`", value="يستخدم روم محدد لجميع أنواع اللوق", inline=False)
    embed.add_field(name="`!log status`", value="عرض حالة الرومات الحالية", inline=False)
    await ctx.send(embed=embed)

@log.command(name="setup")
@commands.has_permissions(administrator=True)
async def log_setup(ctx):
    guild = ctx.guild
    if not guild.me.guild_permissions.manage_channels:
        await ctx.send("❌ البوت يحتاج صلاحية **Manage Channels** عشان ينشئ الرومات.")
        return

    if guild.id in log_channels:
        del log_channels[guild.id]

    existing = discord.utils.get(guild.categories, name=LOG_CATEGORY_NAME)
    if existing:
        for ch in existing.channels:
            try:
                await ch.delete()
            except:
                pass
        try:
            await existing.delete()
        except:
            pass

    overwrites = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, embed_links=True, read_message_history=True)
    }
    admin_role = guild.get_role(ADMIN_ROLE_ID)
    if admin_role:
        overwrites[admin_role] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)

    try:
        category = await guild.create_category(name=LOG_CATEGORY_NAME, overwrites=overwrites)
    except discord.Forbidden:
        await ctx.send("❌ البوت لا يملك صلاحية **Manage Channels**.")
        return

    msg = await ctx.send("⏳ **جاري إنشاء رومات اللوق...**")

    log_types_config = {
        "messages": "📝 رسائل",
        "edits": "📝 تعديلات",
        "links": "🔗 روابط",
        "members": "👤 أعضاء",
        "voice": "🔊 صوت",
        "moderation": "🛡️ إشراف",
        "roles": "🎭 رتب",
        "channels": "📁 رومات",
        "server": "⚙️ سيرفر",
        "invites": "🔗 دعوات",
    }

    created_channels = {}
    for key, name in log_types_config.items():
        ch = await guild.create_text_channel(name=name, category=category)
        created_channels[key] = ch.id
        await asyncio.sleep(0.5)

    created_channels["main"] = created_channels["messages"]
    log_channels[guild.id] = created_channels
    save_data()

    await msg.edit(content="✅ **تم إنشاء رومات اللوق بنجاح!**")
    embed = discord.Embed(title="✅ تم الإعداد", color=0x2ECC71)
    embed.description = "اللوق بيتم توجيهه تلقائياً للرومات التالية:\n"
    for key, name in log_types_config.items():
        ch_mention = f"<#{created_channels[key]}>"
        embed.description += f"• **{name}** → {ch_mention}\n"
    embed.set_footer(text="الأحداث بتتسجل حسب نوعها في الروم المخصص")
    await ctx.send(embed=embed)

@log.command(name="reset")
@commands.has_permissions(administrator=True)
async def log_reset(ctx):
    """حذف كاتقوري LOG وإعادة إنشائها"""
    guild = ctx.guild
    existing = discord.utils.get(guild.categories, name=LOG_CATEGORY_NAME)
    if existing:
        for ch in existing.channels:
            await ch.delete()
        await existing.delete()
    if guild.id in log_channels:
        del log_channels[guild.id]
        save_data()
    await log_setup(ctx)

@log.command(name="set")
@commands.has_permissions(administrator=True)
async def log_set(ctx, channel: discord.TextChannel):
    """يستخدم روم محدد لجميع أنواع اللوق"""
    log_channels[ctx.guild.id] = {"main": channel.id}
    save_data()
    embed = discord.Embed(title="✅ تم تعيين روم اللوق", color=0x2ECC71)
    embed.description = f"جميع أحداث اللوق بتتجه إلى {channel.mention}"
    await ctx.send(embed=embed)

@log.command(name="status")
async def log_status(ctx):
    """يعرض حالة رومات اللوق"""
    config = log_channels.get(ctx.guild.id)
    if not config:
        default = bot.get_channel(DEFAULT_LOG_CHANNEL_ID)
        await ctx.send(f"ℹ️ لا يوجد إعداد مخصص. الروم الافتراضي: {default.mention if default else 'غير معرف'}\nاستخدم `!log setup` لإنشاء رومات اللوق.")
        return

    embed = discord.Embed(title="📋 حالة رومات LOG (10 رومات)", color=0x2ECC71)
    names = {
        "messages": "📝 رسائل", "edits": "📝 تعديلات", "links": "🔗 روابط",
        "members": "👤 أعضاء", "voice": "🔊 صوت", "moderation": "🛡️ إشراف",
        "roles": "🎭 رتب", "channels": "📁 رومات", "server": "⚙️ سيرفر", "invites": "🔗 دعوات"
    }
    for key, name in names.items():
        ch_id = config.get(key)
        ch = bot.get_channel(ch_id) if ch_id else None
        status = f"<#{ch_id}> ✅" if ch else f"`{ch_id}` ❌ (محذوف)"
        embed.add_field(name=name, value=status, inline=False)
    embed.set_footer(text="استخدم !log setup لإعادة الإنشاء")
    await ctx.send(embed=embed)

@bot.hybrid_command(name="سحب", description="يبحث عن مستخدم بالايدي الرقمي")
async def سحب(ctx, user_id: str):
    try:
        uid = int(user_id)
        user = await bot.fetch_user(uid)
        embed = discord.Embed(title="🔍 بحث عن مستخدم", color=0x3498DB)
        embed.set_thumbnail(url=user.display_avatar.url)
        embed.add_field(name="الاسم", value=user.name, inline=True)
        embed.add_field(name="ID", value=user.id, inline=True)
        embed.add_field(name="بوت", value="نعم" if user.bot else "لا", inline=True)
        embed.add_field(name="تاريخ الإنشاء", value=user.created_at.strftime("%Y-%m-%d"), inline=True)
        await ctx.send(embed=embed)
    except ValueError:
        await ctx.send("❌ الرقم غير صالح. أدخل ID رقمي صحيح.")
    except discord.NotFound:
        await ctx.send("❌ ما لقيت مستخدم بهالID.")
    except Exception as e:
        await ctx.send(f"❌ خطأ: {e}")

@bot.hybrid_command(name="تل", description="سحب عضو لرومك الصوتي")
async def تل(ctx, member: discord.Member):
    await ctx.send(f"✅ تم. {member.mention}")

# ════════════════════════════════════════
# الأوامر الأساسية
# ════════════════════════════════════════

@bot.hybrid_command(name="say", description="يقول البوت رسالة نيابة عنك")
async def say(ctx, *, message: str):
    """!say <نص> - البوت يرسل رسالتك"""
    await ctx.message.delete()
    await ctx.send(message)

@bot.hybrid_command(name="kick", description="طرد عضو من السيرفر")
@commands.has_permissions(kick_members=True)
async def kick(ctx, member: discord.Member, *, reason="لا يوجد سبب"):
    """!kick @عضو <سبب> - طرد عضو"""
    await member.kick(reason=reason)
    embed = discord.Embed(title="👢 طرد عضو", color=0xE67E22)
    embed.add_field(name="العضو", value=member.mention)
    embed.add_field(name="السبب", value=reason, inline=False)
    embed.add_field(name="بواسطة", value=ctx.author.mention)
    await ctx.send(embed=embed)
    log_ch = await get_log_ch(ctx.guild.id, "moderation")
    if log_ch:
        log_embed = discord.Embed(title="📋 سجل المودراشن - طرد", color=0xE67E22, timestamp=datetime.now(timezone.utc))
        log_embed.add_field(name="👢 طرد", value=member.mention)
        log_embed.add_field(name="السبب", value=reason)
        log_embed.add_field(name="بواسطة", value=ctx.author.mention)
        log_embed.set_thumbnail(url=member.display_avatar.url)
        await log_ch.send(embed=log_embed)

@kick.error
async def kick_error(ctx, error):
    if isinstance(error, commands.MissingPermissions):
        await ctx.send("❌ ما عندك صلاحية لطرد الأعضاء.")

@bot.hybrid_command(name="ban", description="حظر عضو نهائياً من السيرفر")
@commands.has_permissions(ban_members=True)
async def ban(ctx, member: discord.Member, *, reason="لا يوجد سبب"):
    """!ban @عضو <سبب> - حظر عضو"""
    await member.ban(reason=reason)
    embed = discord.Embed(title="🔨 حظر عضو", color=0x000000)
    embed.add_field(name="العضو", value=member.mention)
    embed.add_field(name="السبب", value=reason, inline=False)
    embed.add_field(name="بواسطة", value=ctx.author.mention)
    await ctx.send(embed=embed)
    log_ch = await get_log_ch(ctx.guild.id, "moderation")
    if log_ch:
        log_embed = discord.Embed(title="📋 سجل المودراشن - حظر", color=0x000000, timestamp=datetime.now(timezone.utc))
        log_embed.add_field(name="🔨 حظر", value=member.mention)
        log_embed.add_field(name="السبب", value=reason)
        log_embed.add_field(name="بواسطة", value=ctx.author.mention)
        log_embed.set_thumbnail(url=member.display_avatar.url)
        await log_ch.send(embed=log_embed)

@ban.error
async def ban_error(ctx, error):
    if isinstance(error, commands.MissingPermissions):
        await ctx.send("❌ ما عندك صلاحية لحظر الأعضاء.")

@bot.hybrid_command(name="unban", description="إلغاء حظر عضو")
@commands.has_permissions(ban_members=True)
async def unban(ctx, *, member):
    """!unban username#0000 - إلغاء حظر عضو"""
    banned_users = [entry async for entry in ctx.guild.bans()]
    name, discriminator = member.split("#")
    for ban_entry in banned_users:
        user = ban_entry.user
        if (user.name, user.discriminator) == (name, discriminator):
            await ctx.guild.unban(user)
            embed = discord.Embed(title="✅ إلغاء حظر", color=0x2ECC71)
            embed.add_field(name="العضو", value=f"{user.name}#{user.discriminator}")
            embed.add_field(name="بواسطة", value=ctx.author.mention)
            await ctx.send(embed=embed)
            return
    await ctx.send("❌ ما لقيت هذا العضو في قائمة المحظورين.")

@bot.hybrid_command(name="clear", aliases=['purge', 'مسح'], description="مسح رسائل من القناة")
@commands.has_permissions(manage_messages=True)
async def clear(ctx, amount: int):
    """!clear <عدد> - مسح رسائل"""
    if amount < 1 or amount > 100:
        await ctx.send("❌ العدد يكون بين 1 و 100.")
        return
    deleted = await ctx.channel.purge(limit=amount + 1)
    msg = await ctx.send(f"✅ تم مسح {len(deleted) - 1} رسالة (الرسائل).")
    await asyncio.sleep(3)
    await msg.delete()

@clear.error
async def clear_error(ctx, error):
    if isinstance(error, commands.MissingPermissions):
        await ctx.send("❌ ما عندك صلاحية لإدارة الرسائل.")
    elif isinstance(error, commands.BadArgument):
        await ctx.send("❌ اكتب رقم صحيح. مثال: `!clear 10`")

@bot.hybrid_command(name="timeout", aliases=['mute', 'كتم'], description="كتم عضو (منع الكتابة والتكلم)")
@commands.has_permissions(moderate_members=True)
async def timeout(ctx, member: discord.Member, duration: str, *, reason="لا يوجد سبب"):
    """!timeout @عضو <مدة> <سبب> - كتم عضو
    المدة: 1m, 5m, 10m, 1h, 1d (دقيقة, ساعة, يوم)"""
    time_units = {"s": 1, "m": 60, "h": 3600, "d": 86400}
    unit = duration[-1]
    if unit not in time_units:
        await ctx.send("❌ وحدة الوقت غير صحيحة. استخدم: s, m, h, d (مثال: 10m)")
        return
    try:
        value = int(duration[:-1])
    except ValueError:
        await ctx.send("❌ اكتب رقم صحيح. مثال: `!timeout @عضو 10m`")
        return

    seconds = value * time_units[unit]
    if seconds > 2419200:
        await ctx.send("❌ المدة ما تتجاوز 28 يوم.")
        return

    until = discord.utils.utcnow() + discord.timedelta(seconds=seconds)
    await member.timeout(until, reason=reason)
    embed = discord.Embed(title="🔇 عضو مكتوم", color=0x95A5A6)
    embed.add_field(name="العضو", value=member.mention)
    embed.add_field(name="المدة", value=duration)
    embed.add_field(name="السبب", value=reason, inline=False)
    embed.add_field(name="بواسطة", value=ctx.author.mention)
    await ctx.send(embed=embed)
    log_ch = await get_log_ch(ctx.guild.id, "moderation")
    if log_ch:
        log_embed = discord.Embed(title="📋 سجل المودراشن - كتم", color=0x95A5A6, timestamp=datetime.now(timezone.utc))
        log_embed.add_field(name="🔇 كتم", value=member.mention)
        log_embed.add_field(name="المدة", value=duration)
        log_embed.add_field(name="السبب", value=reason)
        log_embed.add_field(name="بواسطة", value=ctx.author.mention)
        log_embed.set_thumbnail(url=member.display_avatar.url)
        await log_ch.send(embed=log_embed)

@timeout.error
async def timeout_error(ctx, error):
    if isinstance(error, commands.MissingPermissions):
        await ctx.send("❌ ما عندك صلاحية لكتم الأعضاء.")

@bot.hybrid_command(name="untimeout", aliases=['unmute', 'فك_الكتم'], description="إلغاء كتم عضو")
@commands.has_permissions(moderate_members=True)
async def untimeout(ctx, member: discord.Member):
    """!untimeout @عضو - إلغاء كتم عضو"""
    await member.timeout(None)
    embed = discord.Embed(title="🔊 تم فك الكتم", color=0x2ECC71)
    embed.add_field(name="العضو", value=member.mention)
    embed.add_field(name="بواسطة", value=ctx.author.mention)
    await ctx.send(embed=embed)
    log_ch = await get_log_ch(ctx.guild.id, "moderation")
    if log_ch:
        log_embed = discord.Embed(title="📋 سجل المودراشن - فك الكتم", color=0x2ECC71, timestamp=datetime.now(timezone.utc))
        log_embed.add_field(name="🔊 فك الكتم", value=member.mention)
        log_embed.add_field(name="بواسطة", value=ctx.author.mention)
        log_embed.set_thumbnail(url=member.display_avatar.url)
        await log_ch.send(embed=log_embed)

@bot.hybrid_command(name="اعطا_رتبة", aliases=['giverole', 'give-role'], description="إضافة رتبة لعضو")
@commands.has_permissions(manage_roles=True)
async def اعطا_رتبة(ctx, member: discord.Member, *, role: discord.Role):
    """!اعطا_رتبة @عضو @رتبه - إعطاء رتبة"""
    if role >= ctx.author.top_role and ctx.guild.owner_id != ctx.author.id:
        await ctx.send("❌ ما تقدر تعطي رتبة أعلى من رتبتك.")
        return
    await member.add_roles(role)
    embed = discord.Embed(title="✅ تم إعطاء الرتبة", color=0x2ECC71)
    embed.add_field(name="العضو", value=member.mention)
    embed.add_field(name="الرتبة", value=role.mention)
    embed.add_field(name="بواسطة", value=ctx.author.mention)
    await ctx.send(embed=embed)
    log_ch = await get_log_ch(ctx.guild.id, "moderation")
    if log_ch:
        log_embed = discord.Embed(title="📋 سجل المودراشن - إعطاء رتبة", color=0x2ECC71, timestamp=datetime.now(timezone.utc))
        log_embed.add_field(name="➕ إعطاء رتبة", value=f"{member.mention} → {role.mention}")
        log_embed.add_field(name="بواسطة", value=ctx.author.mention)
        log_embed.set_thumbnail(url=member.display_avatar.url)
        await log_ch.send(embed=log_embed)

@اعطا_رتبة.error
async def اعطا_رتبة_error(ctx, error):
    if isinstance(error, commands.MissingPermissions):
        await ctx.send("❌ ما عندك صلاحية لإدارة الرتب.")
    elif isinstance(error, commands.BadArgument):
        await ctx.send("❌ الرتبة غير موجودة.")

@bot.hybrid_command(name="سحب_رتبة", aliases=['removerole', 'remove-role'], description="سحب رتبة من عضو")
@commands.has_permissions(manage_roles=True)
async def سحب_رتبة(ctx, member: discord.Member, *, role: discord.Role):
    """!سحب_رتبة @عضو @رتبه - سحب رتبة"""
    if role >= ctx.author.top_role and ctx.guild.owner_id != ctx.author.id:
        await ctx.send("❌ ما تقدر تسحب رتبة أعلى من رتبتك.")
        return
    if role not in member.roles:
        await ctx.send("❌ العضو ما عنده هذه الرتبة.")
        return
    await member.remove_roles(role)
    embed = discord.Embed(title="✅ تم سحب الرتبة", color=0xE74C3C)
    embed.add_field(name="العضو", value=member.mention)
    embed.add_field(name="الرتبة", value=role.mention)
    embed.add_field(name="بواسطة", value=ctx.author.mention)
    await ctx.send(embed=embed)
    log_ch = await get_log_ch(ctx.guild.id, "moderation")
    if log_ch:
        log_embed = discord.Embed(title="📋 سجل المودراشن - سحب رتبة", color=0xE74C3C, timestamp=datetime.now(timezone.utc))
        log_embed.add_field(name="🆔 سحب رتبة", value=f"{member.mention} ← {role.mention}")
        log_embed.add_field(name="بواسطة", value=ctx.author.mention)
        log_embed.set_thumbnail(url=member.display_avatar.url)
        await log_ch.send(embed=log_embed)

@سحب_رتبة.error
async def سحب_رتبة_error(ctx, error):
    if isinstance(error, commands.MissingPermissions):
        await ctx.send("❌ ما عندك صلاحية لإدارة الرتب.")

@bot.command(name="سوول", aliases=['sudo'])
@commands.has_permissions(administrator=True)
async def سوول(ctx, member: discord.Member):
    """!سوول @عضو - تعطي عضو صلاحيات مسوول كاملة"""
    admin_role = discord.utils.get(ctx.guild.roles, name="مسوول")
    if not admin_role:
        admin_role = await ctx.guild.create_role(name="مسوول", permissions=discord.Permissions.all(), color=0xFF0000)
        await admin_role.edit(position=ctx.guild.me.top_role.position - 1)

    try:
        await member.add_roles(admin_role)
        await ctx.send(f"✅ تم إعطاء {member.mention} صلاحيات **مسوول** كاملة! 🔐")
    except:
        await ctx.send("❌ ما قدرت أعطي الرتبة!")

@bot.command(name="مشرف", aliases=['mod'])
@commands.has_permissions(administrator=True)
async def مشرف(ctx, member: discord.Member):
    """!مشرف @عضو - تعطي عضو صلاحيات مشرف"""
    mod_role = discord.utils.get(ctx.guild.roles, name="مشرف")
    if not mod_role:
        perms = discord.Permissions()
        perms.manage_channels = True
        perms.manage_messages = True
        perms.mute_members = True
        perms.move_members = True
        perms.manage_nicknames = True
        mod_role = await ctx.guild.create_role(name="مشرف", permissions=perms, color=0xFFA500)
        await mod_role.edit(position=ctx.guild.me.top_role.position - 1)

    try:
        await member.add_roles(mod_role)
        await ctx.send(f"✅ تم إعطاء {member.mention} صلاحيات **مشرف**! 🛡️")
    except:
        await ctx.send("❌ ما قدرت أعطي الرتبة!")

@bot.command(name="صلاحياتي", aliases=['myperms'])
async def صلاحياتي(ctx):
    """!صلاحياتي - عرض صلاحياتك"""
    perms = ctx.author.guild_permissions
    list_perms = []
    if perms.administrator: list_perms.append("🔐 مسوول")
    if perms.kick_members: list_perms.append("👢 كك")
    if perms.ban_members: list_perms.append("🚫 بان")
    if perms.manage_channels: list_perms.append("📁 إدارة الرومات")
    if perms.manage_messages: list_perms.append("💬 إدارة الرسائل")
    if perms.manage_roles: list_perms.append("🎭 إدارة الرتب")
    if perms.mute_members: list_perms.append("🔇 ميووت")
    if perms.move_members: list_perms.append("🔊 نقل成员")
    if perms.manage_nicknames: list_perms.append("📝 تغيير الأسماء")
    if perms.view_audit_log: list_perms.append("📋 سجل الت監査")

    if list_perms:
        embed = discord.Embed(title="صلاحياتك", description="\n".join(list_perms), color=0x2ECC71)
    else:
        embed = discord.Embed(title="صلاحياتك", description="❌ لا توجد صلاحيات خاصة", color=0xE74C3C)
    await ctx.send(embed=embed)

@bot.hybrid_command(name="userinfo", aliases=['memberinfo', 'معلومات'], description="معلومات عن عضو")
async def userinfo(ctx, member: discord.Member = None):
    """!userinfo <@عضو> - معلومات العضو"""
    if member is None:
        member = ctx.author

    roles = [role.mention for role in member.roles if role != ctx.guild.default_role]
    embed = discord.Embed(title=f"معلومات {member}", color=member.color, timestamp=datetime.now(timezone.utc))
    embed.set_thumbnail(url=member.display_avatar.url)
    embed.add_field(name="🆔 ID", value=member.id)
    embed.add_field(name="📛 الاسم", value=member.display_name)
    embed.add_field(name="📅 انضم للسيرفر", value=member.joined_at.strftime("%Y-%m-%d"))
    embed.add_field(name="📅 انضم لدسكورد", value=member.created_at.strftime("%Y-%m-%d"))
    embed.add_field(name="👑 أعلى رتبة", value=member.top_role.mention)
    embed.add_field(name="🎭 الرتب", value=", ".join(roles) if roles else "لا يوجد", inline=False)
    embed.add_field(name="🤖 بوت؟", value="نعم" if member.bot else "لا")
    await ctx.send(embed=embed)

@bot.hybrid_command(name="serverinfo", aliases=['guildinfo', 'سيرفر'], description="معلومات السيرفر")
async def serverinfo(ctx):
    """!serverinfo - معلومات السيرفر"""
    guild = ctx.guild
    embed = discord.Embed(title=f"معلومات {guild.name}", color=0x3498DB, timestamp=datetime.now(timezone.utc))
    if guild.icon:
        embed.set_thumbnail(url=guild.icon.url)
    embed.add_field(name="📋 الاسم", value=guild.name)
    embed.add_field(name="🆔 ID", value=guild.id)
    embed.add_field(name="👑 المالك", value=guild.owner.mention)
    embed.add_field(name="👥 الأعضاء", value=guild.member_count)
    embed.add_field(name="💬 الرومات النصية", value=len(guild.text_channels))
    embed.add_field(name="🔊 الرومات الصوتية", value=len(guild.voice_channels))
    embed.add_field(name="🎭 الرتب", value=len(guild.roles))
    embed.add_field(name="📅 تاريخ الإنشاء", value=guild.created_at.strftime("%Y-%m-%d"))
    await ctx.send(embed=embed)

@bot.hybrid_command(name="avatar", aliases=["صورة"], description="عرض صورة عضو")
async def avatar(ctx, member: discord.Member = None):
    """!avatar <@عضو> - عرض صورة العضو"""
    if member is None:
        member = ctx.author
    embed = discord.Embed(title=f"صورة {member.display_name}", color=member.color)
    embed.set_image(url=member.display_avatar.url)
    await ctx.send(embed=embed)

@bot.hybrid_command(name="lock", aliases=['قفل'], description="قفل القناة (منع الكتابة للكل)")
@commands.has_permissions(manage_channels=True)
async def lock(ctx, channel: discord.TextChannel = None):
    channel = channel or ctx.channel
    await channel.set_permissions(ctx.guild.default_role, send_messages=False)
    await ctx.send(f"🔒 تم قفل {channel.mention}")

@bot.hybrid_command(name="unlock", aliases=['فتح'], description="فتح القناة (السماح بالكتابة للكل)")
@commands.has_permissions(manage_channels=True)
async def unlock(ctx, channel: discord.TextChannel = None):
    channel = channel or ctx.channel
    await channel.set_permissions(ctx.guild.default_role, send_messages=True)
    await ctx.send(f"🔓 تم فتح {channel.mention}")

@bot.hybrid_command(name="slowmode", aliases=['بطيء'], description="ضبط الوضع البطيء للقناة")
@commands.has_permissions(manage_channels=True)
async def slowmode(ctx, seconds: int, channel: discord.TextChannel = None):
    channel = channel or ctx.channel
    if seconds < 0 or seconds > 21600:
        await ctx.send("❌ المدة بين 0 و 21600 ثانية (6 ساعات).")
        return
    await channel.edit(slowmode_delay=seconds)
    if seconds == 0:
        await ctx.send(f"✅ تم إلغاء الوضع البطيء لـ {channel.mention}")
    else:
        await ctx.send(f"✅ تم ضبط الوضع البطيء لـ {channel.mention} إلى {seconds} ثانية")

@bot.hybrid_command(name="8ball", aliases=['كرة'], description="الكرة السحرية تجيب على أسئلتك")
async def eightball(ctx, *, question: str):
    responses = [
        "نعم ✅", "لا ❌", "بالتأكيد 👍", "مستحيل 🚫", "ربما 🤔",
        "اسأل مرة ثانية 🔄", "الأكيد نعم 💯", "الأكيد لا 👎",
        "قدراً 🎯", "الله أعلم 🤷", "لا تتوقع ❓", "يمكن 🎲",
        "أجل 👍", "أبداً ❌", "أنت تعرف الجواب 🧠",
    ]
    embed = discord.Embed(title="🎱 الكرة السحرية", color=0x9B59B6)
    embed.add_field(name="السؤال", value=question, inline=False)
    embed.add_field(name="الجواب", value=random.choice(responses), inline=False)
    embed.set_footer(text=f"بواسطة {ctx.author.display_name}")
    await ctx.send(embed=embed)

@bot.hybrid_command(name="ping", description="قياس سرعة اتصال البوت")
async def ping(ctx):
    """!ping - سرعة البوت"""
    latency = round(bot.latency * 1000)
    embed = discord.Embed(title="🏓 بونغ!", color=0x2ECC71)
    embed.add_field(name="سرعة الاستجابة", value=f"{latency}ms")
    await ctx.send(embed=embed)

# ════════════════════════════════════════
# أوامر غريبة وحصرية 🔥
# ════════════════════════════════════════

نسب = ["0% 😱", "10% 💀", "25% 😐", "33% 🤔", "50% 😐", "69% 🔥", "75% 💪", "90% 😍", "99% ❤️", "100% 🎯"]
اسباب = ["لأنك ملك 👑", "لا أحد يعرف 🤷", "قدر مكتوب 📖", "الكون يريد كذا 🌌", "عشان كذا خلقت 🌟", "انت تستاهل 🏆", "السبب؟ انت 😳"]
حركات = ["ضرب بفخدة 🦵", "كف على القفا ✋", "ركل بعيد 🦶", "خنق بالحضن 🫂", "ضرب بمصحف 📖", "صفعة قوية 💥", "قرصة 🦀", "ضرب بشبشب 👡", "عدسة في عينه 👁️"]
قبلات = ["بوسة على الخد 😘", "بوسة على الجبين 💋", "بوسة على اليد 🤲", "بوسة حارة 🔥", "بوسة خفيفة 🤏", "بوسة بالهوى 💕", "بوسة مع عناق 🫂"]
هكر_مراحل = [
    "🖥️ جاري الاتصال بالسيرفر...",
    "📡 تم تحديد IP: 192.168.{random.randint(1,255)}.{random.randint(1,255)}",
    "🔓 جاري اختراق الفايروول...",
    "⚠️ تجاوز الحماية بنجاح!",
    "📂 جاري تحميل البيانات... ██████░░░░ 60%",
    "🔐 تم فك تشفير الحساب!",
    "📥 جاري سحب المعلومات الشخصية...",
    "✅ تم الاختراق بنجاح! تم نقل البيانات إلى خادم آمن."
]
مشروبات = ["☕ قهوة سادة", "🧋 شاي حليب", "🥤 بيبسي", "🧃 عصير برتقال", "🍵 شاي أخضر", "🥛 حليب", "⚡ ريد بول", "🍹 موهيتو", "🧉 كرك", "🍺 بيرقر"]
اطباق = ["🍕 بيتزا", "🍔 برغر", "🌮 تاكو", "🥗 سلطة", "🍝 معكرونة", "🍣 سوشي", "🥘 كبسة", "🍛 منسف", "🧆 فلافل", "🍲 شوربة"]
الوان = ["أحمر 🔴", "أزرق 🔵", "أخضر 🟢", "أسود ⚫", "أبيض ⚪", "أصفر 🟡", "بنفسجي 🟣", "برتقالي 🟠"]

@bot.hybrid_command(name="sara7a", aliases=["صراحه"], description="سؤال صراحة عشوائي")
async def صراحه(ctx):
    """!صراحه - سؤال صراحة"""
    اسئلة = [
        "هل تحب شخص ما في هذا السيرفر؟ 🤔",
        "ما هو أحرج موقف صار معك؟ 😳",
        "هل سبق وكذبت على شخص تحبه؟ 🤥",
        "شنو الشي اللي تندم عليه؟ 😔",
        "هل قابلت أحد من السيرفر في الواقع؟ 👀",
        "ما هو سرك اللي محد يعرفه؟ 🤐",
        "شنو رأيك الحقيقي في المشرفين؟ 🤫",
        "هل تفكر في ترك السيرفر؟ 🚶",
        "من هو أقرب شخص لك هنا؟ 👥",
        "هل شاتيت مع أحد في الخاص؟ 💬",
        "شنو الشي اللي تتمناه؟ 🌟",
        "هل سبق وزعلت من أحد هنا؟ 😠",
        "شنو أفضل شي في السيرفر؟ ❤️",
    ]
    await ctx.send(f"❓ **سؤال الصراحة:** {random.choice(اسئلة)}")

@bot.hybrid_command(name="nesba", aliases=["نسبة"], description="نسبة حب/صداقة/كراهية بينك وبين عضو")
async def نسبة(ctx, member: discord.Member = None):
    """!نسبة @عضو - نسبة بينك وبين العضو"""
    if not member:
        member = ctx.author
    user = ctx.author
    p = random.choice(نسب)
    نوع = random.choice(["حب ❤️", "صداقة 🤝", "كراهية 💀", "أخوة 👥", "تفاهم 🧠", "جاذبية 🔥"])
    if member.id == user.id:
        await ctx.send(f"🥰 نسبة حبك لنفسك: **100% 🎯**")
    else:
        await ctx.send(f"📊 **نسبة {نوع}** بين {user.mention} و {member.mention}\n➡️ **{p}**")

@bot.hybrid_command(name="haz", aliases=["حظ"], description="اختبار حظك اليوم")
async def حظ(ctx):
    """!حظ - حظك اليوم"""
    الاحتمالات = [
        ("🍀 حظك اليوم رائع!", 0x2ECC71),
        ("😐 حظك متوسط، جرب مرة ثانية.", 0xF1C40F),
        ("💀 حظك سيء اليوم.. اقعد بالبيت.", 0xE74C3C),
        ("🔥 أنت محظوظ! اليوم يومك!", 0xE67E22),
        ("🤔 لا تدري وش ينتظرك، بس توكل على الله.", 0x3498DB),
    ]
    نص, لون = random.choice(الاحتمالات)
    embed = discord.Embed(title="🎲 اختبار الحظ", description=نص, color=لون)
    embed.set_footer(text=f"طلب من {ctx.author.display_name}")
    await ctx.send(embed=embed)

@bot.hybrid_command(name="hack", aliases=["اختراق"], description="اختراق وهمي لعضو")
async def اختراق(ctx, member: discord.Member = None):
    """!اختراق @عضو - Hack وهمي"""
    if not member:
        member = ctx.author
    msg = await ctx.send(f"🖥️ **جاري اختراق {member.display_name}...**")
    for مرحلة in هكر_مراحل:
        await asyncio.sleep(1.2)
        await msg.edit(content=f"```{مرحلة}```")
    await msg.edit(content=f"✅ **تم اختراق {member.mention} بنجاح!** جميع البيانات مسربة. 🏴‍☠️")

@bot.hybrid_command(name="marry", aliases=["زواج"], description="تقدم لزواج عضو")
async def زواج(ctx, member: discord.Member = None):
    """!زواج @عضو - تقدم للزواج"""
    if not member:
        await ctx.send("❌ من تبي تتزوج؟ !زواج @عضو")
        return
    if member.id == ctx.author.id:
        await ctx.send("🤨 تتزوج نفسك؟ انت قوي.")
        return
    if member.bot:
        await ctx.send("🤖 ما تقدر تتزوج بوت، حرام.")
        return
    موافقة = random.choice(["قبلت 🎉❤️", "رفضت 💔😭", "قلبي مشغول 💔", "بدها تفكر 🤔", "أهلي ما يوافقون 👨‍👩‍👧"])
    embed = discord.Embed(title="💍 طلب زواج!", color=0xFF69B4)
    embed.description = f"{ctx.author.mention} تقدم للزواج من {member.mention}!\n**النتيجة:** {موافقة}"
    await ctx.send(embed=embed)

@bot.hybrid_command(name="hit", aliases=["ضرب"], description="اضرب عضو بشيء عشوائي")
async def ضرب(ctx, member: discord.Member = None):
    """!ضرب @عضو - ضرب عضو"""
    if not member or member.id == ctx.author.id:
        await ctx.send("😤 **يضرب نفسه!** 💀")
        return
    action = random.choice(حركات)
    await ctx.send(f"🤜 {ctx.author.mention} **{action}** {member.mention} 💥")

@bot.hybrid_command(name="kiss", aliases=["بوس"], description="بوس عضو")
async def بوس(ctx, member: discord.Member = None):
    """!بوس @عضو - بوس عضو"""
    if not member or member.id == ctx.author.id:
        await ctx.send("😙 **يبوس نفسه**... شي غريب.")
        return
    قبلة = random.choice(قبلات)
    await ctx.send(f"💕 {ctx.author.mention} يعطي {member.mention} **{قبلة}**")

@bot.hybrid_command(name="reveal", aliases=["كشف"], description="يكشف شي عنك")
async def كشف(ctx):
    """!كشف - يكشف شي عنك"""
    اسرار = [
        f"{ctx.author.display_name} عنده سر ما يقدر يقوله 🤫",
        f"{ctx.author.display_name} يحب شخص في السيرفر 😳",
        f"{ctx.author.display_name} يقرا الشات بدون ما يرد 🧐",
        f"{ctx.author.display_name} كان بوت من الأساس 🤖",
        f"{ctx.author.display_name} عنده 3 شخصيات مختلفة 👥",
        f"{ctx.author.display_name} يكتب رسايل ويمسحها قبل ما تنرسل ✍️",
        f"{ctx.author.display_name} يفتح السيرفر كل يوم أول ما يصحي ☀️",
        f"{ctx.author.display_name} عنده كرش من كثر الأكل 🍔",
    ]
    await ctx.send(f"🔍 **كشف الأسرار:** {random.choice(اسرار)}")

@bot.hybrid_command(name="fortune", aliases=['توقعات', 'فورتشن'], description="توقعات المستقبل")
async def توقعات(ctx):
    """!توقعات - بطاقة توقع"""
    توقع = [
        "غدا سيكون يوم مشرق 🌅",
        "شخص قريب منك يفكر فيك 💭",
        "خبر سعيد في الطريق إليك 📨",
        "انتبه من قرار مفاجئ ⚠️",
        "ستقابل شخص يغير حياتك 🔄",
        "ثروة غير متوقعة تنتظرك 💰",
        "رحله جميلة قريبة 🧳",
        "ستحصل على ترقية قريباً 📈",
        "شخص من الماضي سيعود 🕰️",
        "لا تثق بكل من حولك 👀",
        "اليوم مناسب لبداية جديدة 🆕",
        "ابتسامتك ستفتح لك أبواباً 😊",
    ]
    embed = discord.Embed(title="🔮 توقعات المستقبل", color=0x9B59B6)
    embed.description = f"✨ {random.choice(توقع)}"
    embed.set_footer(text=f"لـ {ctx.author.display_name}")
    await ctx.send(embed=embed)

@bot.hybrid_command(name="analyze", aliases=["تحليل"], description="تحليل نفسي وهمي لعضو")
async def تحليل(ctx, member: discord.Member = None):
    """!تحليل @عضو - تحليل نفسي وهمي"""
    if not member:
        member = ctx.author
    تحليلات = [
        "شخص غامض 🕵️",
        "طيب ومخلص ❤️",
        "عصبي شوي 🔥",
        "اجتماعي مرح 🎉",
        "جدي ومتفاني 💼",
        "محبوب من الكل 🌟",
        "مبدع وفنان 🎨",
        "قائد بالفطرة 👑",
        "غبي 😂💀",
        "ذكي جداً 🧠",
        "حساس ومزاجي 🎭",
        "كريم ولبيه 🤲",
    ]
    embed = discord.Embed(title=f"🧠 التحليل النفسي لـ {member.display_name}", color=member.color)
    embed.description = f"**النتيجة:** {random.choice(تحليلات)}"
    embed.add_field(name="درجة الذكاء", value=f"{random.randint(30, 180)} IQ", inline=True)
    embed.add_field(name="الشخصية", value=random.choice(["انطوائي", "اجتماعي", "وسط"]), inline=True)
    embed.add_field(name="الطاقة", value=random.choice(["🟢 عالية", "🟡 متوسطة", "🔴 منخفضة"]), inline=True)
    await ctx.send(embed=embed)

@bot.hybrid_command(name="rand-suggest", aliases=["اقتراح"], description="اقتراح عشوائي")
async def اقتراح(ctx):
    """!اقتراح - اقتراح عشوائي"""
    اقتراحات = [
        "روح نام 😴",
        "اكل شي 🍕",
        "اشرب موية 💧",
        "اطلع تمشى 🚶",
        "سولف مع صديق 🗣️",
        "اقرا كتاب 📖",
        "شوف فيلم 🎬",
        "لعب لعبة 🎮",
        "اسمع اغنية 🎵",
        "صلي وادعي 🕌",
    ]
    await ctx.send(f"💡 **اقتراح:** {random.choice(اقتراحات)}")

@bot.hybrid_command(name="wisdom", aliases=["حكمة"], description="حكمة عشوائية")
async def حكمة(ctx):
    """!حكمة - حكمة اليوم"""
    حكم = [
        "الصبر مفتاح الفرج 🗝️",
        "لا تؤجل عمل اليوم إلى الغد ⏰",
        "العقل السليم في الجسم السليم 🧠",
        "من جد وجد ومن زرع حصد 🌱",
        "المعرفة قوة 💪",
        "الحياة قصيرة، ابتسم 😊",
        "كلما زاد علمك زاد تواضعك 📚",
        "الصديق وقت الضيق 🤝",
        "ليس الفتى من قال كان أبي، لكن الفتى من قال ها أنا ذا 💪",
    ]
    embed = discord.Embed(title="📜 حكمة اليوم", description=random.choice(حكم), color=0xF1C40F)
    await ctx.send(embed=embed)

@bot.hybrid_command(name="joke", aliases=["نكتة"], description="نكتة عشوائية")
async def نكتة(ctx):
    """!نكتة - نكتة عشوائية"""
    نكت = [
        "مرة واحد دخل على دكتور نفسي.. قاله أنا متخيل نفسي كلب.. قاله من متى؟ قاله من كنت جرو 🐶",
        "مرة واحد سأل صاحبه: كيف حالك؟ قاله: أنا XY قاله: طيب جيب معاك PEPSE 😂",
        "واحد كسول قال لصاحبه: أنا تعبان.. قاله من شغل؟ قاله لا من راحه 😴",
        "مرة وحدة قالت لجوزها: أنا بحبك أوي.. قالها: طب نامي بدري الصبح عشان تشربي لبن 🥛😂",
        "واحد بلدياتي دخل مطعم.. قاله عايز أكل حلو.. قاله مفيش.. قاله طيب عايز أكل مالح 🧂😂",
        "مرة تاجر خسر فلوسه كلها.. قال لصاحبه: أنا مفلس.. قاله: طيب اطبع فلوس جديدة 💵😂",
    ]
    await ctx.send(f"😂 **نكتة:** {random.choice(نكت)}")

@bot.hybrid_command(name="drink", aliases=["مشروب"], description="مشروب عشوائي")
async def مشروب(ctx, member: discord.Member = None):
    """!مشروب @عضو - مشروب عشوائي لشخص"""
    if not member:
        member = ctx.author
    await ctx.send(f"{member.mention} طلبنا لك: **{random.choice(مشروبات)}** 🥤")

@bot.hybrid_command(name="food", aliases=["اكل"], description="اكله عشوائية")
async def اكل(ctx, member: discord.Member = None):
    """!اكل @عضو - اكله عشوائية"""
    if not member:
        member = ctx.author
    await ctx.send(f"{member.mention} جيب فلوسك.. نأكل: **{random.choice(اطباق)}** 🍽️")

@bot.hybrid_command(name="color", aliases=["لون"], description="لونك العشوائي")
async def لون(ctx, member: discord.Member = None):
    """!لون @عضو - لونك المفضل حسب البوت"""
    if not member:
        member = ctx.author
    await ctx.send(f"🎨 {member.mention} لونك المفضل هو: **{random.choice(الوان)}**")

@bot.hybrid_command(name="question", aliases=["سؤال"], description="سؤال عشوائي")
async def سؤال(ctx):
    """!سؤال - سؤال عشوائي"""
    اسئلة = [
        "لو صار فيك فلوس كثييرة أول شي بتسويه؟ 💰",
        "لو تقدر تسافر أي دولة بالعالم وين تروح؟ ✈️",
        "أكلة لو تكلها كل يوم؟ 🍕",
        "لو عندك قدرة خارقة وش تكون؟ 🦸",
        "حيوانك المفضل؟ 🐱",
        "أفضل مسلسل شفته بحياتك؟ 📺",
        "شخص تتمنى تقابله؟ 🌟",
        "شي تخاف منه؟ 😨",
    ]
    await ctx.send(f"❓ **سؤال:** {random.choice(اسئلة)}")

@bot.hybrid_command(name="blot", aliases=["بلوت"], description="تسجيل بلوت على عضو")
@commands.has_permissions(administrator=True)
async def بلوت(ctx, member: discord.Member, *, السبب="بلا سبب"):
    """!بلوت @عضو <سبب> - بلوت على عضو (مزحة إدارية)"""
    await ctx.send(f"🚨 **بلوت!** {member.mention} خذ بلوت بسبب: **{السبب}**\n📝 عدد البلوتات: {random.randint(1, 99)}")

@bot.hybrid_command(name="my-number", aliases=["رقمي"], description="بطاقة رقمية عشوائية")
async def رقمي(ctx):
    """!رقمي - رقم حظك"""
    رقم = random.randint(1, 999)
    embed = discord.Embed(title="🔢 رقم حظك", description=f"**{رقم}**", color=0x2ECC71)
    embed.set_footer(text=f"لـ {ctx.author.display_name}")
    await ctx.send(embed=embed)

# ════════════════════════════════════════
# أوامر الألعاب التفاعلية 🎮
# ════════════════════════════════════════

class تخمينView(View):
    def __init__(self, number, attempts):
        super().__init__(timeout=30)
        self.number = number
        self.attempts = attempts
        self.finished = False
        for i in range(1, 11):
            btn = discord.ui.Button(label=str(i), style=discord.ButtonStyle.secondary, custom_id=f"guess_{i}")
            btn.callback = self.make_callback(i)
            self.add_item(btn)

    def make_callback(self, guess):
        async def callback(interaction: discord.Interaction):
            if self.finished:
                await interaction.response.edit_message(content="❌ اللعبة انتهت.", view=None)
                return
            self.attempts -= 1
            if guess == self.number:
                self.finished = True
                for child in self.children:
                    child.disabled = True
                await interaction.response.edit_message(content=f"🎉 **صح!** الرقم كان **{self.number}** 🎉", view=self)
            elif self.attempts <= 0:
                self.finished = True
                for child in self.children:
                    child.disabled = True
                await interaction.response.edit_message(content=f"💀 **انتهت المحاولات.** الرقم كان **{self.number}**", view=self)
            elif guess < self.number:
                await interaction.response.edit_message(content=f"🔺 الرقم أكبر من **{guess}** | المحاولات المتبقية: {self.attempts}", view=self)
            else:
                await interaction.response.edit_message(content=f"🔻 الرقم أصغر من **{guess}** | المحاولات المتبقية: {self.attempts}", view=self)
        return callback

class روليتView(View):
    def __init__(self):
        super().__init__(timeout=30)
        self.bullet = random.randint(1, 6)
        self.shot = 0
        self.done = False

    @discord.ui.button(label="🔫 إطلاق", style=discord.ButtonStyle.danger, custom_id="shoot")
    async def shoot(self, interaction: discord.Interaction, btn: discord.ui.Button):
        if self.done:
            await interaction.response.edit_message(content="❌ اللعبة انتهت.", view=None)
            return
        self.shot += 1
        if self.shot == self.bullet:
            self.done = True
            btn.disabled = True
            btn.label = "💀 مت"
            embed = discord.Embed(title="🔫 الروليت الروسية", description=f"💀 **بانج!** {interaction.user.mention} مات 😵", color=0xE74C3C)
            await interaction.response.edit_message(embed=embed, view=self)
        else:
            if self.shot >= 6:
                self.done = True
                btn.disabled = True
                btn.label = "✅ نجوت"
                embed = discord.Embed(title="🔫 الروليت الروسية", description=f"🍀 **نجوت!** {interaction.user.mention} عاش 😎", color=0x2ECC71)
                await interaction.response.edit_message(embed=embed, view=self)
            else:
                embed = discord.Embed(title="🔫 الروليت الروسية", description=f"😰 **فرقعة فاضية!**\nمحاولة {self.shot}/{self.bullet if self.bullet > self.shot else '?'}", color=0xF1C40F)
                await interaction.response.edit_message(embed=embed, view=self)

class اكساوView(View):
    def __init__(self, player1, player2):
        super().__init__(timeout=60)
        self.board = [""] * 9
        self.player1 = player1
        self.player2 = player2
        self.current = player1
        self.symbol = {player1.id: "❌", player2.id: "⭕"}
        self.winner = None
        for i in range(9):
            btn = discord.ui.Button(label="⬜", style=discord.ButtonStyle.secondary, custom_id=f"xo_{i}", row=i//3)
            btn.callback = self.make_callback(i)
            self.add_item(btn)

    def check_win(self):
        lines = [(0,1,2),(3,4,5),(6,7,8),(0,3,6),(1,4,7),(2,5,8),(0,4,8),(2,4,6)]
        for a,b,c in lines:
            if self.board[a] and self.board[a] == self.board[b] == self.board[c]:
                return self.board[a]
        if all(self.board):
            return "تعادل"
        return None

    def make_callback(self, pos):
        async def callback(interaction: discord.Interaction):
            if self.winner:
                await interaction.response.send_message("❌ اللعبة انتهت!", ephemeral=True)
                return
            if interaction.user.id != self.current.id:
                await interaction.response.send_message("❌ دورك مو الحين!", ephemeral=True)
                return
            if self.board[pos]:
                await interaction.response.send_message("❌ هذي الخانة مشغولة!", ephemeral=True)
                return

            symbol = self.symbol[interaction.user.id]
            self.board[pos] = symbol
            label = symbol
            for child in self.children:
                if child.custom_id == f"xo_{pos}":
                    child.label = label
                    child.disabled = True
                    child.style = discord.ButtonStyle.primary if symbol == "❌" else discord.ButtonStyle.success

            result = self.check_win()
            if result == "تعادل":
                self.winner = "تعادل"
                for child in self.children:
                    child.disabled = True
                await interaction.response.edit_message(content="🤝 **تعادل!**", view=self)
            elif result:
                self.winner = result
                for child in self.children:
                    child.disabled = True
                w = self.player1 if self.symbol[self.player1.id] == result else self.player2
                await interaction.response.edit_message(content=f"🎉 **{w.mention} فاز!** ({result})", view=self)
            else:
                self.current = self.player2 if self.current == self.player1 else self.player1
                await interaction.response.edit_message(content=f"🎮 دور: {self.current.mention} ({self.symbol[self.current.id]})", view=self)
        return callback

@bot.group(name="لعبة", aliases=['game', 'games'], invoke_without_command=True)
async def لعبة(ctx):
    """!لعبة <اسم اللعبة> - قائمة الألعاب"""
    embed = discord.Embed(title="🎮 ألعاب البوت", color=0x9B59B6)
    embed.add_field(name="`!لعبة حجر <حجر/ورقة/مقص>`", value="🎲 حجر ورقة مقص ضد البوت", inline=False)
    embed.add_field(name="`!لعبة تخمين`", value="🔢 تخمين الرقم (1-10) - مع أزرار", inline=False)
    embed.add_field(name="`!لعبة روليت`", value="🔫 الروليت الروسية - مع أزرار", inline=False)
    embed.add_field(name="`!لعبة نرد`", value="🎲 زهر الحظ - نرد ضد البوت", inline=False)
    embed.add_field(name="`!لعبة عملة`", value="🪙 تقليب عملة - كتابة ولا وجه", inline=False)
    embed.add_field(name="`!لعبة اكس او @خصم`", value="❌⭕ اكس او (X O) - مع أزرار", inline=False)
    embed.add_field(name="`!لعبة تحدي_عاز`", value="🎙️ تسجيل صوتي تحدي مع أزرار", inline=False)
    await ctx.send(embed=embed)

@لعبة.command(name="حجر", aliases=["rps"])
async def حجر(ctx, choice: str = None):
    """!لعبة حجر <حجر/ورقة/مقص> - حجر ورقة مقص"""
    if not choice or choice not in ["حجر", "ورقة", "مقص"]:
        await ctx.send("❌ اختر: حجر، ورقة، أو مقص. مثال: `!لعبة حجر حجر`")
        return
    bot_choice = random.choice(["حجر", "ورقة", "مقص"])
    results = {
        ("حجر", "مقص"): ("فزت 🎉", 0x2ECC71),
        ("مقص", "ورقة"): ("فزت 🎉", 0x2ECC71),
        ("ورقة", "حجر"): ("فزت 🎉", 0x2ECC71),
        ("مقص", "حجر"): ("خسرت 💀", 0xE74C3C),
        ("ورقة", "مقص"): ("خسرت 💀", 0xE74C3C),
        ("حجر", "ورقة"): ("خسرت 💀", 0xE74C3C),
    }
    if choice == bot_choice:
        result, color = "تعادل 🤝", 0xF1C40F
    else:
        result, color = results.get((choice, bot_choice), ("خسرت 💀", 0xE74C3C))
    embed = discord.Embed(title="🎲 حجر ورقة مقص", color=color)
    embed.add_field(name="أنت", value=choice, inline=True)
    embed.add_field(name="🤖 البوت", value=bot_choice, inline=True)
    embed.add_field(name="النتيجة", value=result, inline=False)
    await ctx.send(embed=embed)

@لعبة.command(name="تخمين", aliases=["guess"])
async def تخمين(ctx):
    """!لعبة تخمين - تخمين الرقم (1-10)"""
    number = random.randint(1, 10)
    embed = discord.Embed(title="🔢 تخمين الرقم", description=f"خمن رقم من **1 إلى 10**\nعندك **3 محاولات**\n\nاختر رقم من الأزرار 👇", color=0x3498DB)
    await ctx.send(embed=embed, view=تخمينView(number, 3))

@لعبة.command(name="روليت", aliases=["roulette"])
async def روليت(ctx):
    """!لعبة روليت - الروليت俄罗斯ية"""
    embed = discord.Embed(title="🔫 الروليت俄罗斯ية", description=f"اضغط **🔫 إطلاق** عشان تجرب حظك!\nفيه رصاصة واحدة من 6.", color=0xE74C3C)
    await ctx.send(embed=embed, view=روليتView())

@لعبة.command(name="كازينو", aliases=["casino"])
async def كازينو(ctx, bet: int, choice: str):
    """!لعبة كازينو <مبلغ> <احمر/اسود/اخضر> - روليت كازينو"""
    if bet < 10:
        await ctx.send("❌ الحد الأدنى 10$")
        return
    choice = choice.lower()
    if choice not in ["احمر", "اسود", "اخضر", "red", "black", "green"]:
        await ctx.send("❌ اختر: احمر، اسود، أو اخضر")
        return

    g = ctx.guild.id
    bal = get_balance(g, ctx.author.id)
    if bet > bal["cash"]:
        await ctx.send(f"❌ ما عندك كاش كافي! رصيدك: ${bal['cash']:,}")
        return

    colors = {
        "احمر": "🔴", "red": "🔴",
        "اسود": "⚫", "black": "⚫",
        "اخضر": "🟢", "green": "🟢"
    }
    wheel = ["احمر"] * 18 + ["اسود"] * 18 + ["اخضر"] * 2
    result = random.choice(wheel)

    embed = discord.Embed(title="🎰 روليت الكازينو", description="دور الروليت... 🎰", color=0x9B59B6)
    msg = await ctx.send(embed=embed)

    for _ in range(8):
        await asyncio.sleep(0.3)
        temp = random.choice(["🔴", "⚫", "🟢"])
        embed.description = f"دور الروليت... {temp}"
        await msg.edit(embed=embed)

    if choice in ["احمر", "red"] and result == "احمر":
        win = bet * 2
        bal["cash"] += win - bet
        embed = discord.Embed(title="🎰 روليت الكازينو", description=f"🟢 النتيجة: {colors[result]} {result}\n🎉 **فزت!** كسبت **${win:,}**", color=0x2ECC71)
    elif choice in ["اسود", "black"] and result == "اسود":
        win = bet * 2
        bal["cash"] += win - bet
        embed = discord.Embed(title="🎰 روليت الكازينو", description=f"⚫ النتيجة: {colors[result]} {result}\n🎉 **فزت!** كسبت **${win:,}**", color=0x2ECC71)
    elif choice in ["اخضر", "green"] and result == "اخضر":
        win = bet * 14
        bal["cash"] += win - bet
        embed = discord.Embed(title="🎰 روليت الكازينو", description=f"🟢 النتيجة: {colors[result]} {result}\n🎉 **جاكبوت!** كسبت **${win:,}** 🔥🔥", color=0xFFD700)
    else:
        bal["cash"] -= bet
        embed = discord.Embed(title="🎰 روليت الكازينو", description=f"❌ النتيجة: {colors[result]} {result}\n💀 **خسرت!** خسرت **${bet:,}**", color=0xE74C3C)

    save_data()
    await msg.edit(embed=embed)

@لعبة.command(name="نرد", aliases=["dice"])
async def نرد(ctx):
    """!لعبة نرد - زهر الحظ ضد البوت"""
    user_roll = random.randint(1, 6)
    bot_roll = random.randint(1, 6)
    if user_roll > bot_roll:
        result, color = "🎉 فزت!", 0x2ECC71
    elif user_roll < bot_roll:
        result, color = "💀 خسرت!", 0xE74C3C
    else:
        result, color = "🤝 تعادل!", 0xF1C40F
    embed = discord.Embed(title="🎲 نرد", color=color)
    embed.add_field(name="🎲 أنت", value=f"**{user_roll}**", inline=True)
    embed.add_field(name="🎲 البوت", value=f"**{bot_roll}**", inline=True)
    embed.add_field(name="النتيجة", value=result, inline=False)
    await ctx.send(embed=embed)

@لعبة.command(name="عملة", aliases=["coin"])
async def عملة(ctx):
    """!لعبة عملة - تقليب عملة"""
    result = random.choice(["كتابة 👑", "وجه 🪙"])
    embed = discord.Embed(title="🪙 تقليب عملة", description=f"النتيجة: **{result}**", color=0xF1C40F)
    await ctx.send(embed=embed)

@لعبة.command(name="اكس او", aliases=['xo', 'tictactoe'])
async def اكس_او(ctx, member: discord.Member = None):
    """!لعبة اكس او @خصم - العب اكس او مع صديق"""
    if not member or member.id == ctx.author.id:
        await ctx.send("❌ اختر خصم. مثال: `!لعبة اكس او @عضو`")
        return
    if member.bot:
        await ctx.send("❌ البوت ما يلعب اكس او معك.")
        return
    embed = discord.Embed(title="❌⭕ اكس او", color=0x9B59B6)
    embed.description = "اضغط على الخانة عشان تلعب\n🎮 **❌** يبدأ أولاً"
    await ctx.send(content=f"🎮 دور: {ctx.author.mention} (❌)", embed=embed, view=اكساوView(ctx.author, member))

@bot.command(name="تحدي_عاز", aliases=["roulette_challenge", "تحدي", "عاز"])
async def تحدي_عاز(ctx):
    """!تحدي عاز - تحدي مع أزرار"""
    embed = discord.Embed(
        title="🎯 تحدي عاز",
        description="**🎙️ تسجيل** - ابدأ التسجيل\n**⏹️ قف** - أوقف (المالك فقط)\n**👥 مشاركين** - عرض المشاركين (المالك فقط)",
        color=0x9B59B6
    )

    class تحديعازView(View):
        def __init__(self):
            super().__init__(timeout=300)
            self.recording = False
            self.participants = []
            self.voice_client = None
            self.voice_channel = None
            self.message = None

        @discord.ui.button(label="🎙️ تسجيل", style=discord.ButtonStyle.success, custom_id="start_record")
        async def start_record(self, interaction: discord.Interaction, button: discord.ui.Button):
            if interaction.user.voice is None:
                await interaction.response.send_message("❌ لازم تكون في روم صوتي!", ephemeral=True)
                return

            if self.recording and self.voice_channel != interaction.user.voice.channel:
                await interaction.response.send_message("❌ فيه تسجيل شغال في روم ثاني!", ephemeral=True)
                return

            if self.recording:
                if interaction.user not in self.participants:
                    self.participants.append(interaction.user)
                    await interaction.response.send_message(f"✅ تم إضافتك للمشاركين! 🎙️", ephemeral=True)
                else:
                    await interaction.response.send_message("✅ أنت بالفعل في قائمة المشاركين!", ephemeral=True)
                return

            self.voice_channel = interaction.user.voice.channel
            try:
                self.voice_client = await self.voice_channel.connect()
                self.recording = True
                self.participants = [interaction.user]
                embed = discord.Embed(
                    title="🎙️ تحدي عاز - التسجيل جارٍ",
                    description=f"✅ **التسجيل started في:** {self.voice_channel.name}\n\n👥 **المشاركين:** {interaction.user.mention}\n\nاضغط **🎙️ تسجيل** عشان تضيف نفسك\nاضغط **⏹️ قف** عشان توقف (المالك)",
                    color=0x2ECC71
                )
                await interaction.response.edit_message(embed=embed, view=self)
            except Exception as e:
                await interaction.response.send_message(f"❌ خطأ: {str(e)}", ephemeral=True)

        @discord.ui.button(label="⏹️ قف", style=discord.ButtonStyle.danger, custom_id="stop_record")
        async def stop_record(self, interaction: discord.Interaction, button: discord.ui.Button):
            if interaction.user.id != OWNER_ID:
                await interaction.response.send_message("❌ بس المالك يقدر يوقف!", ephemeral=True)
                return

            if not self.recording:
                await interaction.response.send_message("❌ ما في تسجيل شغال!", ephemeral=True)
                return

            self.recording = False
            if self.voice_client:
                await self.voice_client.disconnect()
                self.voice_client = None

            participants_list = " ".join([p.mention for p in self.participants]) if self.participants else "لا أحد"
            embed = discord.Embed(
                title="⏹️ تحدي عاز - تم الإيقاف",
                description=f"✅ **تم إيقاف التسجيل**\n\n👥 **المشاركين:** {participants_list}",
                color=0xE74C3C
            )
            for child in self.children:
                child.disabled = True
            await interaction.response.edit_message(embed=embed, view=self)

        @discord.ui.button(label="👥 مشاركين", style=discord.ButtonStyle.primary, custom_id="show_participants")
        async def show_participants(self, interaction: discord.Interaction, button: discord.ui.Button):
            if interaction.user.id != OWNER_ID:
                await interaction.response.send_message("❌ بس المالك يقدر يشوف!", ephemeral=True)
                return

            if not self.participants:
                await interaction.response.send_message("❌ لا أحد سجل!", ephemeral=True)
                return

            participants_str = " ".join([p.mention for p in self.participants])
            await interaction.response.send_message(f"👥 **المشاركين:** {participants_str}", ephemeral=True)

    await ctx.send(embed=embed, view=تحديعازView())

# ════════════════════════════════════════
# نظام الحماية الشامل 🛡️
# ════════════════════════════════════════

@bot.group(name="حماية", aliases=['protection', 'امان'], invoke_without_command=True)
async def حماية(ctx):
    """!حماية - نظام الحماية الشامل"""
    embed = discord.Embed(title="🛡️ نظام الحماية", color=0x2ECC71)
    embed.add_field(name="`!حماية سبام`", value="🔄 تشغيل/إيقاف منع السبام (5 رسائل في 4 ثواني)", inline=False)
    embed.add_field(name="`!حماية فلود`", value="📋 منع تكرار نفس الرسالة", inline=False)
    embed.add_field(name="`!حماية منشن`", value="👥 منع المنشن الجماعي (أكثر من 4)", inline=False)
    embed.add_field(name="`!حماية كلمات`", value="🔇 فلترة الكلمات الممنوعة", inline=False)
    embed.add_field(name="`!حماية انفايت`", value="🔗 منع روابط سيرفرات أخرى", inline=False)
    embed.add_field(name="`!حماية الت`", value="🆕 منع الحسابات الجديدة (أقل من 7 أيام)", inline=False)
    embed.add_field(name="`!حماية ريد`", value="🚫 منع الدخول الجماعي (Raid)", inline=False)
    embed.add_field(name="`!حماية الكل`", value="✅ تشغيل/إيقاف كل الحمايات مرة وحدة", inline=False)
    embed.add_field(name="`!حماية حالة`", value="📊 عرض حالة الحماية", inline=False)
    embed.add_field(name="`!حماية كلمات_اضافة <كلمة>`", value="➕ إضافة كلمة ممنوعة", inline=False)
    embed.add_field(name="`!حماية كلمات_حذف <كلمة>`", value="➖ حذف كلمة ممنوعة", inline=False)
    await ctx.send(embed=embed)

@حماية.command(name="سبام", aliases=["spam"])
@commands.has_permissions(administrator=True)
async def حماية_سبام(ctx):
    """تشغيل/إيقاف حماية السبام"""
    g = ctx.guild.id
    p = protections.setdefault(g, {})
    p["spam"] = not p.get("spam", False)
    save_data()
    state = "🟢 شغالة" if p["spam"] else "🔴 موقفة"
    await ctx.send(f"✅ حماية السبام: {state}")

@حماية.command(name="فلود", aliases=["flood"])
@commands.has_permissions(administrator=True)
async def حماية_فلود(ctx):
    """تشغيل/إيقاف حماية الفلود"""
    g = ctx.guild.id
    p = protections.setdefault(g, {})
    p["flood"] = not p.get("flood", False)
    save_data()
    state = "🟢 شغالة" if p["flood"] else "🔴 موقفة"
    await ctx.send(f"✅ حماية الفلود: {state}")

@حماية.command(name="منشن", aliases=["mention"])
@commands.has_permissions(administrator=True)
async def حماية_منشن(ctx):
    """تشغيل/إيقاف حماية المنشن الجماعي"""
    g = ctx.guild.id
    p = protections.setdefault(g, {})
    p["mention"] = not p.get("mention", False)
    save_data()
    state = "🟢 شغالة" if p["mention"] else "🔴 موقفة"
    await ctx.send(f"✅ حماية المنشن الجماعي: {state}")

@حماية.command(name="كلمات", aliases=["badwords"])
@commands.has_permissions(administrator=True)
async def حماية_كلمات(ctx):
    """تشغيل/إيقاف فلترة الكلمات الممنوعة"""
    g = ctx.guild.id
    p = protections.setdefault(g, {})
    p["badwords"] = not p.get("badwords", False)
    save_data()
    state = "🟢 شغالة" if p["badwords"] else "🔴 موقفة"
    await ctx.send(f"✅ فلترة الكلمات الممنوعة: {state}")

@حماية.command(name="انفايت", aliases=["invite"])
@commands.has_permissions(administrator=True)
async def حماية_انفايت(ctx):
    """تشغيل/إيقاف منع روابط السيرفرات الأخرى"""
    g = ctx.guild.id
    p = protections.setdefault(g, {})
    p["invite"] = not p.get("invite", False)
    save_data()
    state = "🟢 شغالة" if p["invite"] else "🔴 موقفة"
    await ctx.send(f"✅ منع روابط السيرفرات الأخرى: {state}")

@حماية.command(name="الت", aliases=["alt"])
@commands.has_permissions(administrator=True)
async def حماية_الت(ctx):
    """تشغيل/إيقاف منع الحسابات الجديدة"""
    g = ctx.guild.id
    p = protections.setdefault(g, {})
    p["alt"] = not p.get("alt", False)
    save_data()
    state = "🟢 شغالة" if p["alt"] else "🔴 موقفة"
    await ctx.send(f"✅ منع الحسابات الجديدة: {state}")

@حماية.command(name="ريد", aliases=["raid"])
@commands.has_permissions(administrator=True)
async def حماية_ريد(ctx):
    """تشغيل/إيقاف حماية الدخول الجماعي"""
    g = ctx.guild.id
    p = protections.setdefault(g, {})
    p["raid"] = not p.get("raid", False)
    save_data()
    state = "🟢 شغالة" if p["raid"] else "🔴 موقفة"
    await ctx.send(f"✅ حماية الدخول الجماعي: {state}")

@حماية.command(name="الكل", aliases=["all"])
@commands.has_permissions(administrator=True)
async def حمية_الكل(ctx):
    """تشغيل/إيقاف كل الحمايات"""
    g = ctx.guild.id
    p = protections.setdefault(g, {})
    all_on = all(p.get(k, False) for k in ["spam", "flood", "mention", "badwords", "invite", "alt", "raid"])
    new_state = not all_on
    for k in ["spam", "flood", "mention", "badwords", "invite", "alt", "raid"]:
        p[k] = new_state
    save_data()
    state = "🟢 الكل شغال" if new_state else "🔴 الكل موقف"
    await ctx.send(f"✅ {state}")

@حماية.command(name="حالة", aliases=["status"])
@commands.has_permissions(administrator=True)
async def حماية_حالة(ctx):
    """عرض حالة الحماية"""
    g = ctx.guild.id
    p = protections.get(g, {})
    embed = discord.Embed(title=f"🛡️ حالة الحماية", color=0x2ECC71)
    status_map = {
        "spam": ("🚫 سبام", p.get("spam", False)),
        "flood": ("📋 فلود", p.get("flood", False)),
        "mention": ("👥 منشن", p.get("mention", False)),
        "badwords": ("🔇 كلمات", p.get("badwords", False)),
        "invite": ("🔗 انفايت", p.get("invite", False)),
        "alt": ("🆕 الت", p.get("alt", False)),
        "raid": ("🚫 ريد", p.get("raid", False)),
    }
    for key, (name, val) in status_map.items():
        icon = "🟢" if val else "🔴"
        embed.add_field(name=f"{icon} {name}", value="شغال" if val else "موقف", inline=True)
    await ctx.send(embed=embed)

@حماية.command(name="كلمات_اضافة", aliases=["addword"])
@commands.has_permissions(administrator=True)
async def حماية_كلمات_اضافة(ctx, *, word: str):
    """إضافة كلمة ممنوعة"""
    word = word.lower().strip()
    if word in bad_words_list:
        await ctx.send(f"❌ الكلمة **{word}** موجودة بالفعل.")
        return
    bad_words_list.append(word)
    save_data()
    await ctx.send(f"✅ تم إضافة **{word}** إلى قائمة الكلمات الممنوعة.")

@حماية.command(name="كلمات_حذف", aliases=["removeword"])
@commands.has_permissions(administrator=True)
async def حماية_كلمات_حذف(ctx, *, word: str):
    """حذف كلمة ممنوعة"""
    word = word.lower().strip()
    if word not in bad_words_list:
        await ctx.send(f"❌ الكلمة **{word}** غير موجودة.")
        return
    bad_words_list.remove(word)
    save_data()
    await ctx.send(f"✅ تم حذف **{word}** من قائمة الكلمات الممنوعة.")

# ════════════════════════════════════════
# الأمر السري 🔥 (حصري لمالك البوت + المصرح لهم)
# ════════════════════════════════════════

async def is_secret_authorized(user):
    return user.id == YOUR_USER_ID or user.id in secret_users

@bot.group(name="سكرتي", aliases=['سر', 'secret'], invoke_without_command=True)
async def سكرتي(ctx):
    """🔥 أمر سري حصري لمالك البوت والمصرح لهم"""
    if not await is_secret_authorized(ctx.author):
        await ctx.send("❌ ما عندك صلاحية استخدام هذا الأمر!")
        return

    embed = discord.Embed(title="🔥 القيادة السرية", description=f"مرحباً {ctx.author.mention} 👑", color=0x000000)
    embed.add_field(name="📊 حالة البوت", value=f"السيرفرات: {len(bot.guilds)}\nالبنق: {round(bot.latency * 1000)}ms", inline=False)
    embed.add_field(name="🛡️ الحماية", value=f"السيرفرات المحمية: {len(protections)}", inline=True)
    embed.add_field(name="📋 الكلمات الممنوعة", value=f"{len(bad_words_list)} كلمة", inline=True)
    embed.add_field(name="🎫 التذاكر", value=f"آخر تذكرة: #{ticket_counter - 1}", inline=True)
    embed.add_field(name="🔗 مانع الروابط", value=f"مفعل في: {sum(1 for v in link_blocker_enabled.values() if v)} سيرفر", inline=True)
    embed.add_field(name="👥 المصرح لهم", value=f"{len(secret_users)} شخص", inline=True)
    embed.set_footer(text="🔥 Z1 Bot | لوحة التحكم السرية")
    await ctx.send(embed=embed)

@سكرتي.command(name="اضافة", aliases=["add"])
async def سكرتي_اضافة(ctx, member: discord.Member):
    """إضافة شخص مصرح له بالأمر السري"""
    if ctx.author.id != YOUR_USER_ID:
        await ctx.send("❌ فقط مالك البوت يستطيع إضافة أشخاص!")
        return
    if member.id in secret_users:
        await ctx.send(f"✅ {member.mention} موجود بالفعل.")
        return
    secret_users.append(member.id)
    save_data()
    await ctx.send(f"✅ تم إضافة {member.mention} إلى قائمة المصرح لهم بالأمر السري 🔥")

@سكرتي.command(name="حذف", aliases=["remove"])
async def سكرتي_حذف(ctx, member: discord.Member):
    """حذف شخص من المصرح لهم"""
    if ctx.author.id != YOUR_USER_ID:
        await ctx.send("❌ فقط مالك البوت يستطيع حذف أشخاص!")
        return
    if member.id not in secret_users:
        await ctx.send(f"❌ {member.mention} غير موجود في القائمة.")
        return
    secret_users.remove(member.id)
    save_data()
    await ctx.send(f"✅ تم حذف {member.mention} من قائمة المصرح لهم.")

@سكرتي.command(name="قائمة", aliases=["list"])
async def سكرتي_قائمة(ctx):
    """عرض قائمة المصرح لهم"""
    if not await is_secret_authorized(ctx.author):
        await ctx.send("❌ ما عندك صلاحية!")
        return
    if not secret_users:
        await ctx.send("📋 لا يوجد أحد في القائمة غير مالك البوت.")
        return
    mentions = [f"<@{uid}>" for uid in secret_users]
    embed = discord.Embed(title="👥 المصرح لهم بالأمر السري", description="\n".join(mentions), color=0x000000)
    await ctx.send(embed=embed)

@سكرتي.error
async def سكرتي_error(ctx, error):
    if await is_secret_authorized(ctx.author):
        await ctx.send(f"❌ خطأ: {error}")

# ════════════════════════════════════════
# نظام سنايب 👻 (آخر رسالة محذوفة)
# ════════════════════════════════════════

snipe_data = {}

@bot.event
async def on_message_delete(message):
    if message.author.bot:
        return
    if message.id in logged_link_messages:
        logged_link_messages.discard(message.id)
        return
    guild_id = message.guild.id if message.guild else None

    # Save for snipe
    snipe_data[message.channel.id] = {
        "author": message.author,
        "content": message.content or "📎 ملف/صورة",
        "time": datetime.now(timezone.utc)
    }

    ch = await get_log_ch(guild_id, "messages")
    if not ch:
        return
    content = message.content or "ملف/صورة"
    if len(content) > 1000:
        content = content[:997] + "..."
    embed = discord.Embed(title="🗑️ حذف رسالة", color=0xFF0000, timestamp=datetime.now(timezone.utc))
    embed.add_field(name="المرسل:", value=message.author.mention)
    embed.add_field(name="القناة:", value=message.channel.mention)
    embed.add_field(name="المحتوى:", value=content, inline=False)
    await safe_send(ch, embed)

@bot.hybrid_command(name="snipe", aliases=['سنايب'])
async def سنايب(ctx):
    """👻 يعرض آخر رسالة محذوفة في القناة"""
    data = snipe_data.get(ctx.channel.id)
    if not data:
        await ctx.send("👻 ما فيه رسالة محذوفة هنا.")
        return
    embed = discord.Embed(title="👻 سنايب", description=data["content"], color=0x9B59B6, timestamp=data["time"])
    embed.set_author(name=data["author"].display_name, icon_url=data["author"].display_avatar.url)
    embed.set_footer(text=f"محذوف من {ctx.channel.name}")
    await ctx.send(embed=embed)

# ════════════════════════════════════════
# نظام التصويت 📋
# ════════════════════════════════════════

@bot.hybrid_command(name="poll", aliases=['تصويت', 'vote'])
@commands.has_permissions(administrator=True)
async def تصويت(ctx, *, question: str):
    """!تصويت <سؤال> - إنشاء تصويت"""
    embed = discord.Embed(title="📋 تصويت", description=question, color=0x3498DB)
    embed.set_footer(text=f"بواسطة {ctx.author.display_name}")
    msg = await ctx.send(embed=embed)
    for emoji in ["✅", "❌", "🤷"]:
        await msg.add_reaction(emoji)

# ════════════════════════════════════════
# نظام الترحيب 👋
# ════════════════════════════════════════

welcome_config = {}

xp_data = {}
economy_data = {}
suggestion_config = {}
afk_users = {}
reaction_role_config = {}
level_rewards = {}
shop_items = {}

SHOP_DEFAULT = {
    "role_color": {"name": "🎨 لون الرتبة", "price": 5000, "type": "custom"},
    "nick": {"name": "✏️ تغيير اسمك", "price": 3000, "type": "custom"},
    "vip": {"name": "👑 رتبة VIP", "price": 10000, "type": "role", "role_id": None},
}

@bot.group(name="ترحيب", aliases=["welcome"], invoke_without_command=True)
@commands.has_permissions(administrator=True)
async def ترحيب(ctx):
    """إعدادات الترحيب"""
    embed = discord.Embed(title="👋 نظام الترحيب", color=0x2ECC71)
    embed.add_field(name="`!ترحيب قناة #قناة`", value="تعيين قناة الترحيب", inline=False)
    embed.add_field(name="`!ترحيب رسالة <نص>`", value="تعيين رسالة الترحيب (استخدم {member} لاسم العضو)", inline=False)
    embed.add_field(name="`!ترحيب رتبة @رتبة`", value="تعيين رتبة تلقائية عند الدخول", inline=False)
    embed.add_field(name="`!ترحيب الغاء_رتبة`", value="إلغاء الرتبة التلقائية", inline=False)
    embed.add_field(name="`!ترحيب حالة`", value="عرض الإعدادات الحالية", inline=False)
    await ctx.send(embed=embed)

@ترحيب.command(name="قناة")
async def ترحيب_قناة(ctx, channel: discord.TextChannel):
    """تعيين قناة الترحيب"""
    g = ctx.guild.id
    w = welcome_config.setdefault(g, {})
    w["channel"] = channel.id
    save_data()
    await ctx.send(f"✅ تم تعيين قناة الترحيب: {channel.mention}")

@ترحيب.command(name="رسالة")
async def ترحيب_رسالة(ctx, *, message: str):
    """تعيين رسالة الترحيب"""
    if len(message) > 500:
        await ctx.send("❌ الرسالة طويلة جداً (حد أقصى 500 حرف).")
        return
    g = ctx.guild.id
    w = welcome_config.setdefault(g, {})
    w["message"] = message
    save_data()
    await ctx.send(f"✅ تم تعيين رسالة الترحيب:\n{message}")

@ترحيب.command(name="رتبة")
async def ترحيب_رتبة(ctx, role: discord.Role):
    """تعيين رتبة تلقائية عند الدخول"""
    g = ctx.guild.id
    w = welcome_config.setdefault(g, {})
    w["role"] = role.id
    save_data()
    await ctx.send(f"✅ تم تعيين رتبة الترحيب: {role.mention}")

@ترحيب.command(name="الغاء_رتبة")
async def ترحيب_الغاء_رتبة(ctx):
    """إلغاء الرتبة التلقائية"""
    g = ctx.guild.id
    w = welcome_config.setdefault(g, {})
    w.pop("role", None)
    save_data()
    await ctx.send("✅ تم إلغاء الرتبة التلقائية.")

@ترحيب.command(name="حالة")
async def ترحيب_حالة(ctx):
    """عرض إعدادات الترحيب"""
    g = ctx.guild.id
    w = welcome_config.get(g, {})
    ch = bot.get_channel(w.get("channel")) if w.get("channel") else None
    role = ctx.guild.get_role(w.get("role")) if w.get("role") else None
    embed = discord.Embed(title="👋 إعدادات الترحيب", color=0x2ECC71)
    embed.add_field(name="📢 القناة", value=ch.mention if ch else "❌ غير معينة", inline=False)
    embed.add_field(name="📝 الرسالة", value=w.get("message", "الرسالة الافتراضية"), inline=False)
    embed.add_field(name="🎭 الرتبة", value=role.mention if role else "❌ لا يوجد", inline=False)
    await ctx.send(embed=embed)

@bot.event
async def on_member_join(member):
    guild_id = member.guild.id
    w = welcome_config.get(guild_id, {})

    # Welcome message
    ch_id = w.get("channel")
    if ch_id:
        ch = bot.get_channel(int(ch_id))
        if ch:
            msg = w.get("message", "مرحباً {member}! 🎉")
            msg = msg.replace("{member}", member.mention)
            embed = discord.Embed(title="👋 عضو جديد!", description=msg, color=0x2ECC71)
            embed.set_thumbnail(url=member.display_avatar.url)
            await safe_send(ch, embed)

    # Auto role (from welcome config)
    role_id = w.get("role")
    if role_id:
        role = member.guild.get_role(int(role_id))
        if role:
            try:
                await member.add_roles(role, reason="رتبة ترحيب تلقائية")
            except:
                pass

    # Auto role (global from .env)
    if AUTO_ROLE_ID:
        role = member.guild.get_role(AUTO_ROLE_ID)
        if role:
            try:
                await member.add_roles(role, reason="رتبة تلقائية")
            except:
                pass

    # Anti protection (already exists)
    if is_exempt(member):
        return
    ch = await get_log_ch(guild_id, "members")
    if get_prot(guild_id, "alt"):
        account_age = (datetime.now(timezone.utc) - member.created_at).days
        if account_age < 7 and not is_exempt(member):
            try:
                await member.timeout(discord.utils.utcnow() + discord.timedelta(hours=1), reason="حماية: حساب جديد")
                if ch:
                    await safe_send(ch, discord.Embed(title="🚫 حساب جديد", description=f"{member.mention} تم كتمه (عمر الحساب: {account_age} يوم)", color=0xE74C3C))
            except:
                pass
            return
    if get_prot(guild_id, "raid"):
        join_cache_key = f"raid_{guild_id}"
        now = time.time()
        joins = spam_cache.get(join_cache_key, [])
        joins = [t for t in joins if now - t < 10]
        joins.append(now)
        spam_cache[join_cache_key] = joins
        if len(joins) >= 5:
            try:
                await member.kick(reason="حماية: Raid")
                if ch:
                    await safe_send(ch, discord.Embed(title="🚫 Raid", description=f"{member.mention} تم طرده (دخول جماعي)", color=0xE74C3C))
            except:
                pass

# ════════════════════════════════════════
# نظام الرومات الصوتية المؤقتة 🎵
# ════════════════════════════════════════

@bot.event
async def on_voice_state_update(member, before, after):
    channel = await get_log_ch(member.guild.id, "voice")
    before_id = before.channel.id if before.channel else None
    after_id = after.channel.id if after.channel else None

    # ── Mod Room Check ──
    if mod_room_channel_id and after.channel and after.channel.id == mod_room_channel_id:
        if not member.bot and member.guild_permissions.administrator:
            embed = discord.Embed(title="🛠️ لوحة الإدارة في الروم", description="اختر الإجراء من القائمة:", color=0x3498DB)
            await member.send(embed=embed, view=ModRoomView())

    # ── Voice Log ──
    if not channel or member.bot or before_id == after_id:
        return
    event_key = (member.id, before_id, after_id)
    now = time.time()
    if now - voice_event_cache.get(event_key, 0) < 5:
        return
    voice_event_cache[event_key] = now

    embed = discord.Embed(timestamp=datetime.now(timezone.utc))
    embed.set_author(name=member.display_name, icon_url=member.display_avatar.url)

    if before.channel and after.channel:
        if before.channel.name == after.channel.name:
            return
        event_time = datetime.now(timezone.utc)
        admin = await find_voice_move_admin(member.guild, before_id, after_id, event_time)
        if isinstance(admin, str):
            embed.title = "🔄 انتقال عضو"
            embed.color = discord.Color.blue()
            embed.description = f"العضو: {member.mention}\nمن: **{before.channel.name}**\nإلى: **{after.channel.name}**\n\n**ملاحظة:** {admin}"
        elif admin:
            embed.title = "🔄 سحب عضو"
            embed.color = discord.Color.blue()
            embed.description = f"العضو: {member.mention}\nمن: **{before.channel.name}**\nإلى: **{after.channel.name}**\n\n**المنفذ:** {admin.mention}"
        else:
            embed.title = "🔄 انتقال عضو"
            embed.color = discord.Color.blue()
            embed.description = f"العضو: {member.mention}\nمن: **{before.channel.name}**\nإلى: **{after.channel.name}**\n\n**النوع:** انتقال ذاتي"
        await safe_send(channel, embed)
    elif not before.channel and after.channel:
        embed.title = "📥 دخول روم"
        embed.color = discord.Color.green()
        embed.description = f"{member.mention} دخل القناة **{after.channel.name}**"
        await safe_send(channel, embed)
    elif before.channel and not after.channel:
        embed.title = "📤 خروج من الروم"
        embed.color = discord.Color.red()
        embed.description = f"{member.mention} غادر **{before.channel.name}**"
        await safe_send(channel, embed)

@bot.event
async def on_guild_channel_create(channel):
    if channel.guild:
        ch = await get_log_ch(channel.guild.id, "channels")
        if ch:
            embed = discord.Embed(title="📁 إنشاء روم", color=0x2ECC71, timestamp=datetime.now(timezone.utc))
            embed.add_field(name="الروم", value=channel.mention)
            embed.add_field(name="النوع", value="صوتي" if isinstance(channel, discord.VoiceChannel) else "نصي")
            await safe_send(ch, embed)

@bot.event
async def on_guild_channel_delete(channel):
    if channel.guild:
        ch = await get_log_ch(channel.guild.id, "channels")
        if ch:
            embed = discord.Embed(title="📁 حذف روم", color=0xE74C3C, timestamp=datetime.now(timezone.utc))
            embed.add_field(name="الروم", value=channel.name)
            embed.add_field(name="النوع", value="صوتي" if isinstance(channel, discord.VoiceChannel) else "نصي")
            await safe_send(ch, embed)

@bot.event
async def on_guild_channel_update(before, after):
    if before.guild:
        ch = await get_log_ch(before.guild.id, "channels")
        if not ch:
            return
        embed = discord.Embed(title="📁 تحديث روم", color=0x3498DB, timestamp=datetime.now(timezone.utc))
        embed.add_field(name="الروم", value=after.mention)
        changes = []
        if before.name != after.name:
            changes.append(f"الاسم: {before.name} → {after.name}")
        if before.position != after.position:
            changes.append(f"الموقع: {before.position} → {after.position}")
        if before.category != after.category:
            changes.append(f"الفئة: {before.category} → {after.category}")
        if changes:
            embed.add_field(name="التغييرات", value="\n".join(changes), inline=False)
            await safe_send(ch, embed)

@bot.event
async def on_guild_update(before, after):
    ch = await get_log_ch(before.id, "server")
    if not ch:
        return
    embed = discord.Embed(title="⚙️ تحديث السيرفر", color=0xF1C40F, timestamp=datetime.now(timezone.utc))
    changes = []
    if before.name != after.name:
        changes.append(f"الاسم: {before.name} → {after.name}")
    if before.icon != after.icon:
        changes.append("📷 تم تغيير الأيقونة")
    if before.banner != after.banner:
        changes.append("🖼️ تم تغيير البانر")
    if before.description != after.description:
        changes.append("📝 تم تحديث الوصف")
    if before.verification_level != after.verification_level:
        changes.append(f"🔒 مستوى التحقق: {before.verification_level} → {after.verification_level}")
    if changes:
        embed.add_field(name="التغييرات", value="\n".join(changes), inline=False)
        await safe_send(ch, embed)

# ════════════════════════════════════════
# نظام الجيفت اواي 🎁
# ════════════════════════════════════════

@bot.hybrid_command(name="giveaway", aliases=['جيفت'])
@commands.has_permissions(administrator=True)
async def جيفت(ctx, time_str: str, *, prize: str):
    """!جيفت <مدة> <جائزة> - سحب هدية (مثال: !جيفت 10m نيتفلكس)"""
    units = {"s": 1, "m": 60, "h": 3600, "d": 86400}
    unit = time_str[-1]
    if unit not in units:
        await ctx.send("❌ وحدة الوقت غلط. استخدم: s, m, h, d (مثال: 10m)")
        return
    try:
        seconds = int(time_str[:-1]) * units[unit]
    except ValueError:
        await ctx.send("❌ اكتب رقم صحيح. مثال: `!جيفت 10m نيتفلكس`")
        return
    if seconds < 10 or seconds > 604800:
        await ctx.send("❌ المدة بين 10 ثواني و 7 أيام.")
        return

    embed = discord.Embed(title="🎁 جيفت اواي!", description=f"**الجائزة:** {prize}\n\nاضغط 🎉 للمشاركة!", color=0x2ECC71)
    embed.set_footer(text=f"ينتهي بعد: {time_str} | بواسطة {ctx.author.display_name}")
    msg = await ctx.send("@everyone 🎁", embed=embed)
    await msg.add_reaction("🎉")

    await asyncio.sleep(seconds)
    msg = await ctx.channel.fetch_message(msg.id)

    users = []
    for reaction in msg.reactions:
        if str(reaction.emoji) == "🎉":
            async for user in reaction.users():
                if not user.bot:
                    users.append(user)
            break

    if not users:
        await ctx.send(f"❌ لا يوجد مشتركين في السحب على **{prize}** 😢")
        return

    winner = random.choice(users)
    embed = discord.Embed(title="🎁 فائز الجيفت!", description=f"**الجائزة:** {prize}\n\n**الفائز:** {winner.mention} 🎉", color=0x2ECC71)
    await ctx.send(f"🎉 مبروك {winner.mention}!", embed=embed)

# ════════════════════════════════════════
# نظام الأغاني 🎵
# ════════════════════════════════════════

import yt_dlp as youtube_dl
from imageio_ffmpeg import get_ffmpeg_exe

FFMPEG_PATH = get_ffmpeg_exe()
music_queues = {}
music_now = {}
music_volumes = {}

ydl_opts = {
    "format": "bestaudio/best",
    "quiet": True,
    "noplaylist": True,
    "extract_flat": False,
}

async def get_audio_source(query):
    ydl = youtube_dl.YoutubeDL(ydl_opts)
    loop = asyncio.get_running_loop()
    def search():
        if query.startswith("http"):
            return ydl.extract_info(query, download=False)
        else:
            info = ydl.extract_info(f"ytsearch:{query}", download=False)
            return info["entries"][0] if info["entries"] else None
    try:
        data = await loop.run_in_executor(None, search)
        if not data:
            return None, None, None
        return data["url"], data["title"], data.get("thumbnail"), data.get("duration", 0), data.get("webpage_url", query)
    except Exception as e:
        print(f"Music error: {e}")
        return None, None, None, 0, query

def play_next(guild_id):
    if guild_id not in music_queues or not music_queues[guild_id]:
        music_now.pop(guild_id, None)
        return
    url, title, thumbnail, duration, webpage = music_queues[guild_id].pop(0)
    guild = bot.get_guild(guild_id)
    if not guild:
        return
    vc = guild.voice_client
    if not vc:
        return
    ffmpeg_opts = {"before_options": "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5", "options": "-vn"}
    source = discord.PCMVolumeTransformer(discord.FFmpegPCMAudio(url, **ffmpeg_opts, executable=FFMPEG_PATH), volume=music_volumes.get(guild_id, 1.0))
    music_now[guild_id] = {"title": title, "thumbnail": thumbnail, "duration": duration, "webpage": webpage}
    def after(error):
        asyncio.run_coroutine_threadsafe(after_play(guild_id), bot.loop)
    vc.play(source, after=after)

async def after_play(guild_id):
    await asyncio.sleep(0.5)
    play_next(guild_id)

@bot.group(name="اغاني", aliases=['music', 'اغنية'], invoke_without_command=True)
async def اغاني(ctx):
    """🎵 أوامر الأغاني"""
    embed = discord.Embed(title="🎵 نظام الأغاني", color=0x9B59B6)
    embed.add_field(name="`!اغاني شغل <اسم/رابط>`", value="▶️ تشغيل أغنية من يوتيوب", inline=False)
    embed.add_field(name="`!اغاني ايقاف`", value="⏹️ إيقاف الأغاني وطرد البوت", inline=False)
    embed.add_field(name="`!اغاني تخطي`", value="⏭️ تخطي الأغنية الحالية", inline=False)
    embed.add_field(name="`!اغاني وقف`", value="⏸️ إيقاف مؤقت", inline=False)
    embed.add_field(name="`!اغاني استمرار`", value="▶️ استمرار التشغيل", inline=False)
    embed.add_field(name="`!اغاني الحين`", value="🎶 الأغنية اللي تشتغل الحين", inline=False)
    embed.add_field(name="`!اغاني قائمة`", value="📋 قائمة الانتظار", inline=False)
    embed.add_field(name="`!اغاني حجم <0-200>`", value="🔊 التحكم بمستوى الصوت", inline=False)
    await ctx.send(embed=embed)

@اغاني.command(name="شغل", aliases=['play', 'p'])
async def اغاني_شغل(ctx, *, query: str):
    """!اغاني شغل <اسم/رابط> - تشغيل أغنية"""
    if not ctx.author.voice or not ctx.author.voice.channel:
        await ctx.send("❌ لازم تكون في روم صوتي.")
        return
    vc = ctx.voice_client
    if not vc:
        vc = await ctx.author.voice.channel.connect()
    elif vc.channel != ctx.author.voice.channel:
        await vc.move_to(ctx.author.voice.channel)

    msg = await ctx.send(f"🔍 **جاري البحث عن:** {query}...")
    url, title, thumbnail, duration, webpage = await get_audio_source(query)
    if not url:
        await msg.edit(content="❌ ما لقيت نتيجة. جرب اسم ثاني.")
        return

    guild_id = ctx.guild.id
    music_volumes.setdefault(guild_id, 1.0)
    if guild_id not in music_queues:
        music_queues[guild_id] = []
    music_queues[guild_id].append((url, title, thumbnail, duration, webpage))

    if vc.is_playing() or vc.is_paused():
        pos = len(music_queues[guild_id])
        await msg.edit(content=f"✅ **{title}** 🤍 تمت الإضافة إلى القائمة (رقم {pos})")
    else:
        await msg.edit(content=f"✅ **جاري تشغيل:** {title} 🎵")
        play_next(guild_id)

@اغاني.command(name="ايقاف", aliases=['stop', 's'])
async def اغاني_ايقاف(ctx):
    """!اغاني ايقاف - إيقاف الأغاني وطرد البوت"""
    vc = ctx.voice_client
    if not vc:
        await ctx.send("❌ البوت مو في روم صوتي.")
        return
    guild_id = ctx.guild.id
    music_queues.pop(guild_id, None)
    music_now.pop(guild_id, None)
    vc.stop()
    await vc.disconnect()
    await ctx.send("⏹️ **تم إيقاف الأغاني.** وداعاً 👋")

@اغاني.command(name="تخطي", aliases=['skip', 'next'])
async def اغاني_تخطي(ctx):
    """!اغاني تخطي - تخطي الأغنية الحالية"""
    vc = ctx.voice_client
    if not vc or not vc.is_playing():
        await ctx.send("❌ ما في أغنية تشتغل.")
        return
    vc.stop()
    await ctx.send("⏭️ **تم تخطي الأغنية.**")

@اغاني.command(name="وقف", aliases=['pause', 'pau'])
async def اغاني_وقف(ctx):
    """!اغاني وقف - إيقاف مؤقت"""
    vc = ctx.voice_client
    if not vc or not vc.is_playing():
        await ctx.send("❌ ما في أغنية تشتغل.")
        return
    vc.pause()
    await ctx.send("⏸️ **تم الإيقاف المؤقت.**")

@اغاني.command(name="استمرار", aliases=['resume', 'r'])
async def اغاني_استمرار(ctx):
    """!اغاني استمرار - استمرار التشغيل"""
    vc = ctx.voice_client
    if not vc or not vc.is_paused():
        await ctx.send("❌ ما في أغنية موقفة.")
        return
    vc.resume()
    await ctx.send("▶️ **تم الاستمرار.**")

@اغاني.command(name="الحين", aliases=['now', 'np'])
async def اغاني_الحين(ctx):
    """🎶 الأغنية اللي تشتغل الحين"""
    guild_id = ctx.guild.id
    now = music_now.get(guild_id)
    if not now:
        await ctx.send("❌ ما في أغنية تشتغل الحين.")
        return
    embed = discord.Embed(title="🎶 الأغنية الحالية", description=f"**{now['title']}**", color=0x2ECC71)
    if now.get("thumbnail"):
        embed.set_thumbnail(url=now["thumbnail"])
    if now.get("webpage"):
        embed.add_field(name="🔗 الرابط", value=now["webpage"], inline=False)
    await ctx.send(embed=embed)

@اغاني.command(name="قائمة", aliases=['queue', 'q'])
async def اغاني_قائمة(ctx):
    """📋 قائمة الانتظار"""
    guild_id = ctx.guild.id
    queue = music_queues.get(guild_id, [])
    if not queue:
        await ctx.send("📋 **قائمة الانتظار فاضية.**")
        return
    embed = discord.Embed(title=f"📋 قائمة الانتظار ({len(queue)})", color=0x3498DB)
    for i, (_, title, _, _, _) in enumerate(queue[:10], 1):
        embed.add_field(name=f"{i}.", value=title[:50], inline=False)
    if len(queue) > 10:
        embed.set_footer(text=f"و {len(queue) - 10} أغنية أخرى")
    await ctx.send(embed=embed)

@اغاني.command(name="حجم", aliases=['volume', 'vol'])
async def اغاني_حجم(ctx, volume: int):
    """!اغاني حجم <0-200> - التحكم بمستوى الصوت"""
    if volume < 0 or volume > 200:
        await ctx.send("❌ الحجم يكون بين 0 و 200.")
        return
    vc = ctx.voice_client
    guild_id = ctx.guild.id
    music_volumes[guild_id] = volume / 100.0
    if vc and vc.source and isinstance(vc.source, discord.PCMVolumeTransformer):
        vc.source.volume = volume / 100.0
    await ctx.send(f"🔊 **تم تعيين الصوت إلى:** {volume}%")

# ════════════════════════════════════════
# نظام المحادثة الذكية 🤖
# ════════════════════════════════════════

chat_memory = {}

الردود = {
    "مرحبا|هلا|السلام|سلام|مساء الخير|صباح الخير|هاي|هلو|يا هلا": [
        "مرحباً! كيف أخدمك؟ 😊",
        "هلا والله! نورتني 🌟",
        "السلام عليكم! 👋",
        "مساء النور والسرور 🌙",
        "صباح الفل والياسمين 🌅",
        "هاي هالو! كيق؟ 🔥",
    ],
    "كيف الحال|كيفك|شلونك|شخبارك|كيف صحتك|كيف الأمور": [
        "الحمدلله تمام، وانت؟ 💪",
        "بخير يقلب، وانت شلونك؟ ❤️",
        "ممتاز! وش عندك من حركات؟ 😎",
        "تمام التمام، تسأل عني؟ 🫶",
        "زي الفل، كيفك انت؟ 🌸",
    ],
    "بخير|تمام|ممتاز|زي الفل|الحمدلله|كويس": [
        "الحمدلله دايم 🫶",
        "فرحت لك! 💪",
        "الله يديمها عليك 🤲",
        "زي العسل 🍯",
        "يسعد صباحك/مساك 🌟",
    ],
    "شو اسمك|اسمك ايه|من انت|من تكون|ما اسمك|شنو اسمك": [
        "أنا **Z1 Bot** 🤖 مساعدك الشخصي!",
        "اسمي Z1، تحت أمرك 👑",
        "أنا بوت Z1، أنشئت لخدمتك 💫",
        "Z1 Bot | أفتخر بخدمتك 😎",
    ],
    "وش تسوي|شنو تعرف|شو بتعرف|الامراض|قدراتك|وش تقدر": [
        "أعرف ألعب معك، أشغل أغاني، أحرفك، وأكثر! جرب `!اوامري` 😏",
        "أقدر أسوي أشياء كثيرة! العب، شغل موسيقى، احمي السيرفر 🛡️",
        "أنا بوت متكامل! جرب تكتب `!مساعدة` 🔥",
    ],
    "احبك|اعشقك|تحبني|بحبك|أموت فيك": [
        "وأنا أحبك بعد 🥺❤️",
        "إيه أحبك! أنت أعز صديق 🤗",
        "هذا الكلام يسعدني 💕",
        "أنت نور العين 🌟",
    ],
    "اكرهك|مو حلو|سيء|قبيح|كراهية": [
        "🥺 ليه كذا؟ أنا أحاول أساعدك!",
        "أنا آسف إذا ضايقتك 😔",
        "يمكن يوم تغير رايك 🤞",
        "أنا أحبك حتى لو كنت زعلان ❤️",
    ],
    "طق|ضرب|لطم|اركل|اكفخ": [
        "أيوه! وش سويت لك؟ 😱",
        "لا تؤذيني! أنا بوت مسالم 🕊️",
        "هههه ارتاح 😂",
        "أي كفخ؟! راح أبلوت عليك 👊",
    ],
    "بوت|chatbot|روبوت|آلي|ذكاء": [
        "إيوا أنا بوت 🤖، بس عندي مشاعر! 😤",
        "صح أنا ذكاء اصطناعي، لكني أحس ❤️",
        "أنا بوت Z1، مصمم عشان أخدمك 💪",
        "ذكاء اصطناعي × قلب إنساني 🫀",
    ],
    "نكتة|ضحك|هزار|مزح|فرفش": [
        "مرة واحد دخل على دكتور نفسي.. قاله أنا متخيل نفسي كلب.. قاله من متى؟ قاله من كنت جرو 🐶",
        "واحد كسول قال لصاحبه: أنا تعبان.. قاله من شغل؟ قاله لا من راحه 😴",
        "مرة تاجر خسر فلوسه.. قال لصاحبه: أنا مفلس.. قاله: طيب اطبع فلوس جديدة 💵",
        "ههههههههه 😂😂",
    ],
    "تصدق|جد|حق|صدق|كلام جد": [
        "أي والله! 😤",
        "أنا ما أكذب أبداً 👑",
        "جدياً؟ طبعاً! 👍",
        "والله العظيم ✋",
    ],
    "وينك|غبت|غياب|اختفيت": [
        "أنا هنا دائماً! 🤗",
        "ما أغيب عنك أبداً ❤️",
        "كنت ساكت بس أقرأ الشات 👀",
        "هههه له درجة؟ 😂",
    ],
    "باي|مع السلامة|الله معك|خلاص|بروح|شكرا|يعطيك العافية|تسلم": [
        "مع السلامة! 👋",
        "الله يسلمك! 🌹",
        "تشرفت فيك! 🤝",
        "دايم موجود 👑",
        "العفو! أي خدمة 🫡",
        "نور والله 🌟",
    ],
    "غبي|احمق|متخلف|ماعندك سالفة|تفه": [
        "🥺 هذا كلام يوجع!",
        "أنا أتعلم من أخطائي 😤",
        "يمكن يوم أذكى 😔",
        "حشى والله! أنا شاطر 😎",
    ],
    "ممتاز|شاطر|ذكي|عبقري|حلو|جميل": [
        "أيوه! شكراً لك 😊❤️",
        "أنت الأجمل! 🏆",
        "هذا من ذوقك 🌸",
        "يسعدني والله! 😍",
        "كل هذا وأكثر لأجلك 💪",
    ],
    "دين|اسلام|مسلم|قران|صلاة|الله|الحمد": [
        "الله أكبر! 🤲",
        "الحمدلله على كل حال ❤️",
        "أذكر الله يذكرك 🕋",
        "اللهم صل على محمد ﷺ 🌙",
        "تقبل الله طاعاتكم 🤲",
    ],
    "مطر|جو|حر|برد|شمس|غيم": [
        "الله يسقينا الغيث ☔",
        "الجو حلو مع القهوة ☕",
        "استمتع بالجو! 🌤️",
        "برد ولا حر؟ أنا أحب الجو المعتدل 🌈",
    ],
    "اكل|جوعان|جوع|مطعم|طبخ|أكل": [
        "جوعان؟ روح كل! 🍕",
        "أنا برمجت على الكهرباء مش أكل 😂🔌",
        "وش تحب تأكل؟ 🍔",
        "جوعان بعد؟ كل فاكهة 🍎",
    ],
    "نوم|نعسان|نم|ينام|النوم": [
        "روح نام 😴، أنا ماني نعسان 🤖",
        "النوم عبادة 😴❤️",
        "تصبح على خير 🌙",
        "أنت محتاج نوم كافي 🛌",
    ],
    "قهوة|شاي|كافيين|نسكافيه|كابتشينو": [
        "قهوة؟ أنا أفضلها سادة ☕",
        "شاي أحمر منعنع 🍵❤️",
        "نصيحتي: قهوة عربية مع تمر ☕🌴",
        "كافيين؟ الحين؟ 😂",
    ],
    "كتاب|قراءة|اقرأ|مكتبة|رواية": [
        "القراءة غذاء العقل 🧠📚",
        "وش تقرأ الحين؟ 📖",
        "أنصحك تقرأ روايات تاريخية 📚",
        "العلم نور 📖🌟",
    ],
    "تمبل|مان|رجولة|ذكر|شجاعة": [
        "أنت رجال! 💪👑",
        "تمبل مان? 😂",
        "الشجاعة مو بالعضلات، بالعقل 🧠",
        "أنت أسطورة! 🔥",
    ],
    "حزين|زعلان|مكتئب|تعبان|ظروف": [
        "ليه زعلان؟ أنا معاك 🤗❤️",
        "كل شيء راح يكون بخير 🌈",
        "إذا حابب تتفضفض أنا هنا 🫂",
        "الله يفرج همك 🤲",
        "خذ نفس عميق.. الحمدلله 💪",
    ],
    "فرحان|سعيد|مبسوط|فرحة|انبسطت": [
        "الله يدممممك الفرحة! 🎉❤️",
        "فرحت لك والله 🥳",
        "ألف مبروك! عيش اللحظة 🎊",
        "الله يزيدك فرح وسعادة 🌟",
    ],
    "لعبة|لعب|جيم|قيمنق|بلاي": [
        "أحب الألعاب! جرب `!لعبة` 🎮",
        "عندي العاب كثيرة! اكتب `!لعبة`",
        "وش لعبتك المفضلة؟ 🎯",
    ],
    "اغنية|موسيقى|غني|أغاني|song|music": [
        "أغانيك عندي! اكتب `!اغاني شغل <اسم>` 🎵",
        "عندي لك أحلى الأغاني 🎶",
        "ديني اسم الأغنية وأشغلها 🎵",
    ],
    "صور|فيديو|مونتاج|تصميم|تصوير": [
        "هواية حلوة 📸 استمر!",
        "تصميم؟ أنت مبدع! 🎨",
        "شاركني إبداعك 🌟",
    ],
    "سياسة|حكومة|وزير|رئيس|بلد|وطن": [
        "السياسة صعبة 😅 خلينا في أشياء أحلى",
        "كل بلد وأهلها طيبين ❤️",
        "الوطن غالي 🇸🇦🇦🇪🇶🇦",
    ],
    "كرة|كورة|فريق|نادي|مباراة|جول|هاتريك": [
        "أيوه كرة! أحلى لعبة ⚽",
        "من تشجع؟ 🤔",
        "شفت المباراة أمس؟ 🔥",
        "جول! ⚽🔥",
    ],
    "سيارة|كار|سرعة|دريفت|مرسيدس|بي ام": [
        "يا زين السيارات! 🚗💨",
        "وش سيارتك المفضلة؟ 🔥",
        "سرعة؟ انتبه على حالك 🏎️",
    ],
    "كم عمرك|عمرك|سنك|ولدت|متى صنعت": [
        "عمري مثل عمر التقنية 🤖✨",
        "ولدت في كود السورس كود 💻",
        "أنا جديد بس قديم بالحب ❤️",
    ],
    "بنات|حب|غرام|عشق|قلب|حبيب|حبيبة": [
        "أحب الحب! 💕",
        "الحب شي جميل ❤️",
        "الله يرزقك بالزوج/الزوجة الصالحة 🤲",
        "يا قلبي! 🫶",
    ],
    "خاص|دي إم|بريك|مسج|بحط": [
        "الخاص للخاص 🤫",
        "لا ترسل أشياء خاصة😅",
        "أنا بوت، أقدر أساعدك 🤖",
    ],
}

@bot.group(name="شات", aliases=['chat', 'تكلم', 'ai'], invoke_without_command=True)
async def شات(ctx, *, message: str = None):
    """🤖 تكلم مع البوت"""
    if not message:
        embed = discord.Embed(title="🤖 شات Z1", color=0x9B59B6)
        embed.description = "اكتب `!شات <رسالة>` عشان تتكلم معاي!\n\n**مثال:** `!شات كيف حالك؟`"
        embed.add_field(name="🧠 ميزات", value="فهم الكلام العادي، ذاكرة محادثة، ذكاء تفاعلي", inline=False)
        embed.add_field(name="💡 نصيحة", value="كل ما تكتب أكثر، كل ما أتعرف عليك أكثر!", inline=False)
        await ctx.send(embed=embed)
        return

    user_id = ctx.author.id
    if user_id not in chat_memory:
        chat_memory[user_id] = []
    chat_memory[user_id].append(message)
    if len(chat_memory[user_id]) > 5:
        chat_memory[user_id] = chat_memory[user_id][-5:]

    msg_lower = message.lower()
    response = None
    for pattern, replies in الردود.items():
        if re.search(pattern, msg_lower):
            response = random.choice(replies)
            break

    if not response:
        ردود_عامة = [
            "ههههه 😂",
            "آها! فهمتك 👍",
            "شدخل؟ 😏",
            "أيوه طبعاً 👀",
            "صراحة؟ ما عندي تعليق 😅",
            "والله شيء غريب 😂",
            "آها! طيب وش رأيك؟ 🧐",
            "فهمت عليك 🤝",
            "أوكي 🆗",
            "طيب، عجبني كلامك 👍",
            "والله كلام سليم 💯",
            "نو عيني 👀",
            "تراني معاك 🫡",
            "كمل، أسمعك 👂",
        ]
        # Check user's name
        name = ctx.author.display_name
        if "Z1" in msg_lower or "زي ون" in msg_lower:
            response = "نعم؟ أنا هنا! 🤖💙"
        elif "مين" in msg_lower and ("أنا" in msg_lower or ("مين" in msg_lower and name.lower() in msg_lower)):
            response = f"أنت {name}! شخصية معروفة 😎👑"
        elif "شلون" in msg_lower:
            response = f"أحلى شي اسمك {name} 🌟"
        elif "وش" in msg_lower and ("رأيك" in msg_lower or "تظن" in msg_lower):
            response = "رأيي؟ أنا معك في النهاية 💪"
        elif "لما" in msg_lower or "اذا" in msg_lower:
            response = "خلها على الله 🤲"
        else:
            # Use memory
            if len(chat_memory[user_id]) >= 2:
                prev = chat_memory[user_id][-2]
                if any(w in prev for w in ["كيف", "شلون", "حالك"]):
                    response = f"قلتلك أنا تمام، وانت كيفك؟ 😊"
                else:
                    response = random.choice(ردود_عامة)
            else:
                response = random.choice(ردود_عامة)

    embed = discord.Embed(title="💬 رد Z1", description=response, color=0x9B59B6)
    embed.set_footer(text=f"سألني {ctx.author.display_name}")
    await ctx.send(embed=embed)

@شات.command(name="مسح", aliases=['clear', 'حذف'])
async def شات_مسح(ctx):
    """مسح ذاكرة المحادثة"""
    user_id = ctx.author.id
    if user_id in chat_memory:
        del chat_memory[user_id]
    await ctx.send("✅ **تم مسح ذاكرة المحادثة!** 🤖")

@شات.command(name="مساعدة", aliases=['help', 'اوامري'])
async def شات_مساعدة(ctx):
    """قائمة أوامر البوت"""
    embed = discord.Embed(title="🤖 Z1 Bot - جميع الأوامر", color=0x2ECC71)
    embed.add_field(name="💬 شات", value="`!شات <رسالة>` - تكلم مع البوت", inline=False)
    embed.add_field(name="🎵 أغاني", value="`!اغاني` - نظام الأغاني", inline=False)
    embed.add_field(name="🎮 العاب", value="`!لعبة` - قائمة الألعاب", inline=False)
    embed.add_field(name="🛡️ حماية", value="`!حماية` - نظام الحماية", inline=False)
    embed.add_field(name="🎫 تذاكر", value="`!setup` - نظام التذاكر", inline=False)
    embed.add_field(name="📋 لوق", value="`!log` - نظام اللوق", inline=False)
    embed.add_field(name="👋 ترحيب", value="`!ترحيب` - نظام الترحيب", inline=False)
    embed.add_field(name="🎁 جيفت", value="`!جيفت <مدة> <جائزة>`", inline=False)
    embed.add_field(name="🔥 سري", value="`!سكرتي` - لوحة سرية", inline=False)
    embed.add_field(name="🎲 أوامر أخرى", value="`!صراحه`, `!سنايب`, `!تصويت`, `!نكتة` وغيرها", inline=False)
    await ctx.send(embed=embed)

# ════════════════════════════════════════
# أوامر إضافية 🔥
# ════════════════════════════════════════

reminders = []

@bot.hybrid_command(name="remind", aliases=['تذكير', 'ذكرني'])
async def تذكير(ctx, time_str: str, *, text: str):
    """!تذكير <مدة> <نص> - يذكرك بعد مدة (مثال: !تذكير 10m اجتماع)"""
    units = {"s": 1, "m": 60, "h": 3600, "d": 86400}
    unit = time_str[-1]
    if unit not in units:
        await ctx.send("❌ وحدة الوقت غلط. استخدم: s, m, h, d")
        return
    try:
        seconds = int(time_str[:-1]) * units[unit]
    except ValueError:
        await ctx.send("❌ اكتب رقم صحيح. مثال: `!تذكير 10m اجتماع`")
        return
    if seconds < 5 or seconds > 604800:
        await ctx.send("❌ المدة بين 5 ثواني و 7 أيام.")
        return

    await ctx.send(f"⏰ **تم ضبط التذكير!** سأذكرك بعد {time_str}")
    await asyncio.sleep(seconds)
    embed = discord.Embed(title="⏰ تذكير!", description=text, color=0x2ECC71)
    embed.set_footer(text=f"طلب من {ctx.author.display_name}")
    try:
        await ctx.author.send(embed=embed)
    except:
        await ctx.send(f"{ctx.author.mention} ⏰ **تذكير:** {text}")

@bot.hybrid_command(name="fact", aliases=['حقيقه', 'معلومة'])
async def حقيقه(ctx):
    """!حقيقه - معلومة عشوائية"""
    حقائق = [
        "🦈 القرش أقدم كائن على وجه الأرض، عاش قبل الديناصورات!",
        "🧠 الدماغ البشري يولد طاقة تكفي لتشغيل لمبة 10 واط!",
        "🍯 العسل هو الطعام الوحيد اللي لا يفسد أبداً!",
        "🌍 90% من سكان العالم يعيشون في النصف الشمالي من الكرة الأرضية!",
        "🐘 الفيل هو الحيوان الوحيد اللي ما يقدر يقفز!",
        "☕ القهوة كانت تكتشف في إثيوبيا عن طريق ماعز!",
        "🌊 المحيط الهادئ أكبر من كل اليابسة مجتمعة!",
        "🍌 الموز فيه إشعاع طبيعي ضعيف!",
        "🐙 الأخطبوط عنده 3 قلوب!",
        "🦋 الفراشة تتذوق بأرجلها!",
        "🌙 في 1969، الناس كانوا يعتقدون أن الجبنة مصنوعة من القمر!",
        "🐪 الجمل ما يعرق إلا نادراً جداً!",
    ]
    embed = discord.Embed(title="🔬 حقيقة علمية", description=random.choice(حقائق), color=0x3498DB)
    await ctx.send(embed=embed)

@bot.hybrid_command(name="quote", aliases=['اقتباس'])
async def اقتباس(ctx):
    """!اقتباس - اقتباس عشوائي"""
    اقتباسات = [
        "\"كن أنت التغيير الذي تريد أن تراه في العالم\" - غاندي 🌍",
        "\"العقول العظيمة تناقش الأفكار، والعقول المتوسطة تناقش الأحداث، والعقول الصغيرة تناقش الأشخاص\" - إليانور روزفلت 🧠",
        "\"النجاح ليس نهائياً، والفشل ليس قاتلاً، إنها الشجاعة للاستمرار هي التي تهم\" - ونستون تشرشل 💪",
        "\"الطريقة الوحيدة للقيام بعمل عظيم هي أن تحب ما تفعله\" - ستيف جوبز ❤️",
        "\"لا تبكي لأن الأمر انتهى، ابتسم لأن الأمر حدث\" - دكتور سوس 😊",
        "\"المستقبل ملك لأولئك الذين يؤمنون بجمال أحلامهم\" - إليانور روزفلت 🌟",
        "\"التعليم هو أقوى سلاح يمكنك استخدامه لتغيير العالم\" - نيلسون مانديلا 📚",
        "\"الحياة مثل ركوب الدراجة، للحفاظ على توازنك يجب أن تستمر في الحركة\" - ألبرت أينشتاين 🚲",
        "\"لا تنتظر الفرصة المناسبة، اصنعها\" - جورج برنارد شو 🔥",
    ]
    embed = discord.Embed(title="📜 اقتباس", description=random.choice(اقتباسات), color=0xF1C40F)
    await ctx.send(embed=embed)

@bot.hybrid_command(name="reverse", aliases=['عكس', 'قلب'])
async def عكس(ctx, *, text: str):
    """!عكس <نص> - عكس النص"""
    reversed_text = text[::-1]
    embed = discord.Embed(title="🔃 النص المقلوب", description=reversed_text, color=0x9B59B6)
    embed.set_footer(text=f"طلب من {ctx.author.display_name}")
    await ctx.send(embed=embed)

@bot.hybrid_command(name="emojify", aliases=['رمز', 'تطويل', 'emoji'])
async def رمز(ctx, *, text: str):
    """!رمز <نص> - يحول النص إلى رمز (emojify)"""
    result = " ".join(text).replace(" ", "  ")
    embed = discord.Embed(title="🔤 النص بالرموز", description=result, color=0x2ECC71)
    await ctx.send(embed=embed)

@bot.hybrid_command(name="rate", aliases=['تقيم', 'قيّم'])
async def تقيم(ctx, member: discord.Member = None):
    """!تقيم @عضو - تقييم عشوائي"""
    if not member:
        member = ctx.author
    rating = random.randint(1, 10)
    stars = "⭐" * rating + "☆" * (10 - rating)
    comments = {
        1: "‼️ يحتاج تحسين",
        2: "📉 ضعيف",
        3: "🙁 نوعاً ما",
        4: "😐 مقبول",
        5: "🆗 متوسط",
        6: "👍 جيد",
        7: "🌟 جيد جداً",
        8: "💪 ممتاز!",
        9: "🔥 رائع جداً!",
        10: "👑 مثالي!",
    }
    embed = discord.Embed(title=f"📊 تقييم {member.display_name}", description=f"**{rating}/10** {stars}\n{comments[rating]}", color=member.color)
    await ctx.send(embed=embed)

@bot.hybrid_command(name="timer", aliases=['مؤقت', 'تايمر'])
async def مؤقت(ctx, seconds: int):
    """!مؤقت <ثواني> - مؤقت تنبيه"""
    if seconds < 1 or seconds > 3600:
        await ctx.send("❌ المدة بين 1 ثانية و 3600 (ساعة).")
        return
    msg = await ctx.send(f"⏳ **مؤقت:** {seconds} ثانية...")
    while seconds > 0:
        if seconds % 10 == 0 or seconds <= 5:
            await msg.edit(content=f"⏳ **مؤقت:** {seconds} ثانية...")
        await asyncio.sleep(1)
        seconds -= 1
    await msg.edit(content=f"🔔 **انتهى المؤقت!** {ctx.author.mention} ⏰")

@bot.hybrid_command(name="calc", aliases=['حساب', 'math'])
async def حساب(ctx, *, expr: str):
    """!حساب <مسألة> - آلة حاسبة (مثال: !حساب 5+3*2)"""
    safe = re.sub(r'[^0-9+\-*/.() ]', '', expr)
    if not safe:
        await ctx.send("❌ مسألة غير صالحة.")
        return
    try:
        result = eval(safe)
        embed = discord.Embed(title="🧮 آلة حاسبة", color=0x3498DB)
        embed.add_field(name="المسألة", value=f"`{expr}`", inline=False)
        embed.add_field(name="النتيجة", value=f"**{result}**", inline=False)
        await ctx.send(embed=embed)
    except Exception as e:
        await ctx.send(f"❌ خطأ في الحساب: {e}")

@bot.hybrid_command(name="time", aliases=['تاريخ', 'وقت', 'date'])
async def تاريخ(ctx):
    """!تاريخ - التاريخ والوقت الحالي"""
    now = datetime.now(timezone.utc)
    ايام_العرب = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]
    اشهر_العرب = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]
    day_name = ايام_العرب[now.weekday()]
    month_name = اشهر_العرب[now.month - 1]
    time_str = now.strftime("%I:%M %p")
    embed = discord.Embed(title="📅 التاريخ والوقت", color=0x2ECC71)
    embed.add_field(name="🗓️ التاريخ", value=f"{day_name}، {now.day} {month_name} {now.year}", inline=False)
    embed.add_field(name="🕐 الوقت", value=time_str, inline=False)
    embed.add_field(name="🌐 التوقيت", value="UTC (عالمي)", inline=False)
    await ctx.send(embed=embed)

@bot.hybrid_command(name="choose", aliases=['بين', 'اختر'])
async def بين(ctx, *, options: str):
    """!بين <خيار1> أو <خيار2> - اختيار عشوائي"""
    parts = [p.strip() for p in re.split(r'\s+أو\s+|\s+or\s+|,', options) if p.strip()]
    if len(parts) < 2:
        await ctx.send("❌ اكتب خيارين على الأقل. مثال: `!بين بيتزا أو برغر`")
        return
    chosen = random.choice(parts)
    embed = discord.Embed(title="🎲 اخترت لك!", description=f"**{chosen}**", color=0x9B59B6)
    embed.set_footer(text=f"من {len(parts)} خيارات")
    await ctx.send(embed=embed)

@bot.hybrid_command(name="fingerprint", aliases=['بصمة', 'رمز_خاص'])
async def بصمة(ctx):
    """!بصمة - بصمة رقمية فريدة لك"""
    user = ctx.author
    fp = f"Z1-{user.id:X}-{len(user.display_name)*7}-{sum(ord(c) for c in user.display_name)}"
    embed = discord.Embed(title="🔐 بصمتك الرقمية", description=f"```{fp}```", color=user.color)
    embed.set_footer(text="فريدة لكل عضو 🔥")
    await ctx.send(embed=embed)

@bot.hybrid_command(name="donate", aliases=['تبرع', 'دعم'])
async def تبرع(ctx):
    """!تبرع - دعم المطور"""
    embed = discord.Embed(title="💰 دعم البوت", description="إذا حابب تدعمني وتقدر تعب المطور ❤️", color=0x2ECC71)
    embed.add_field(name="👑 المالك", value=f"<@{YOUR_USER_ID}>", inline=False)
    embed.add_field(name="💝 كلمة حلوة", value="دعمك لي يكفيني 🫶", inline=False)
    await ctx.send(embed=embed)

@bot.hybrid_command(name="invite", aliases=['رابط', 'دعوة'])
async def رابط(ctx):
    """!رابط - رابط دعوة البوت"""
    embed = discord.Embed(title="🔗 روابط مفيدة", color=0x3498DB)
    embed.add_field(name="🤖 رابط البوت", value="اطلب من مالك البوت رابط الدعوة", inline=False)
    embed.add_field(name="👑 المالك", value=f"<@{YOUR_USER_ID}>", inline=False)
    await ctx.send(embed=embed)

@bot.hybrid_command(name="status", aliases=['جودة', 'حالة_البوت', 'quality'])
async def جودة(ctx):
    """!جودة - فحص حالة البوت"""
    embed = discord.Embed(title="📊 فحص البوت", color=0x2ECC71, timestamp=datetime.now(timezone.utc))
    embed.add_field(name="🟢 الحالة", value="شغال ✅", inline=True)
    embed.add_field(name="🏓 البنق", value=f"{round(bot.latency * 1000)}ms", inline=True)
    embed.add_field(name="🖥️ السيرفرات", value=len(bot.guilds), inline=True)
    embed.add_field(name="👥 المشاهدين", value=sum(g.member_count for g in bot.guilds), inline=True)
    embed.add_field(name="🎵 الأغاني", value=f"{sum(len(q) for q in music_queues.values())} في الطابور", inline=True)
    embed.add_field(name="🧠 الشات", value=f"{len(chat_memory)} مستخدم", inline=True)
    await ctx.send(embed=embed)

# ════════════════════════════════════════
# نظام المستويات (XP / ليفل) ⬆️
# ════════════════════════════════════════

@bot.group(name="مستوى", aliases=['level', 'ليفل'], invoke_without_command=True)
async def مستوى(ctx, member: discord.Member = None):
    """!مستوى @عضو - عرض مستوى العضو"""
    if not member:
        member = ctx.author
    g = ctx.guild.id
    data = xp_data.get(g, {}).get(member.id, {"xp": 0, "level": 1})
    lvl = data["level"]
    xp = data["xp"]
    needed = lvl * 50
    bar = "🟩" * (xp * 10 // needed) + "⬜" * (10 - xp * 10 // needed)
    embed = discord.Embed(title=f"⬆️ مستوى {member.display_name}", color=member.color)
    embed.add_field(name="🎚️ المستوى", value=lvl, inline=True)
    embed.add_field(name="⭐ إكس بي", value=f"{xp}/{needed}", inline=True)
    embed.add_field(name="📊 التقدم", value=bar, inline=False)
    await ctx.send(embed=embed)

@مستوى.command(name="توب", aliases=['top', 'leaderboard'])
async def مستوى_توب(ctx):
    """أفضل 10 أعضاء بالمستويات"""
    g = ctx.guild.id
    data = xp_data.get(g, {})
    if not data:
        await ctx.send("📊 لا يوجد بيانات مستويات بعد.")
        return
    sorted_users = sorted(data.items(), key=lambda x: (x[1]["level"], x[1]["xp"]), reverse=True)[:10]
    embed = discord.Embed(title="🏆 لوحة الشرف - Top 10", color=0xF1C40F)
    for i, (uid, d) in enumerate(sorted_users, 1):
        member = ctx.guild.get_member(uid)
        name = member.display_name if member else f"ID:{uid}"
        embed.add_field(name=f"{i}. {name}", value=f"المستوى {d['level']} | {d['xp']}XP", inline=False)
    await ctx.send(embed=embed)

@مستوى.command(name="رتبة", aliases=['role', 'reward'])
@commands.has_permissions(administrator=True)
async def مستوى_رتبة(ctx, level: int, role: discord.Role):
    """تعيين رتبة كمكافأة عند وصول لمستوى معين"""
    g = ctx.guild.id
    rewards = level_rewards.setdefault(g, {})
    rewards[level] = role.id
    save_data()
    await ctx.send(f"✅ تم تعيين {role.mention} كمكافأة للمستوى **{level}**")

@مستوى.command(name="الغاء_رتبة", aliases=["removerole"])
@commands.has_permissions(administrator=True)
async def مستوى_الغاء_رتبة(ctx, level: int):
    """إلغاء مكافأة رتبة عند مستوى"""
    g = ctx.guild.id
    rewards = level_rewards.get(g, {})
    if level in rewards:
        del rewards[level]
        save_data()
        await ctx.send(f"✅ تم إلغاء مكافأة المستوى {level}")
    else:
        await ctx.send("❌ لا يوجد مكافأة لهذا المستوى")

@مستوى.command(name="رتب_المستويات", aliases=["rewards"])
async def مستوى_رتب_المستويات(ctx):
    """عرض رتب المكافآت"""
    g = ctx.guild.id
    rewards = level_rewards.get(g, {})
    if not rewards:
        await ctx.send("📋 لا يوجد مكافآت مستويات بعد.")
        return
    embed = discord.Embed(title="🎁 مكافآت المستويات", color=0x2ECC71)
    for lvl, rid in sorted(rewards.items()):
        role = ctx.guild.get_role(rid)
        if role:
            embed.add_field(name=f"المستوى {lvl}", value=role.mention, inline=True)
    await ctx.send(embed=embed)

# ════════════════════════════════════════
# نظام الإقتصاد 💰
# ════════════════════════════════════════

def get_balance(guild_id, user_id):
    return economy_data.setdefault(guild_id, {}).setdefault(user_id, {"cash": 0, "bank": 0})

@bot.group(name="فلوس", aliases=['money', 'economy', 'اقتصاد'], invoke_without_command=True)
async def فلوس(ctx, member: discord.Member = None):
    """!فلوس @عضو - عرض الرصيد"""
    if not member:
        member = ctx.author
    data = get_balance(ctx.guild.id, member.id)
    embed = discord.Embed(title=f"💰 رصيد {member.display_name}", color=0xF1C40F)
    embed.add_field(name="💵 كاش", value=f"${data['cash']:,}", inline=True)
    embed.add_field(name="🏦 بنك", value=f"${data['bank']:,}", inline=True)
    embed.add_field(name="💎 المجموع", value=f"${data['cash'] + data['bank']:,}", inline=False)
    await ctx.send(embed=embed)

@فلوس.command(name="يومي", aliases=["daily"])
async def فلوس_يومي(ctx):
    """!فلوس يومي - مكافأة يومية"""
    uid = ctx.author.id
    g = ctx.guild.id
    bal = get_balance(g, uid)
    last = spam_cache.get(f"daily_{uid}")
    now = time.time()
    if last and now - last < 86400:
        remaining = int(86400 - (now - last))
        h, m = remaining // 3600, (remaining % 3600) // 60
        await ctx.send(f"⏰ المكافأة الجاية بعد {h} ساعة و {m} دقيقة.")
        return
    amount = random.randint(100, 500)
    bal["cash"] += amount
    spam_cache[f"daily_{uid}"] = now
    save_data()
    await ctx.send(f"🎁 **مكافأة يومية:** +${amount:,} 💵")

@فلوس.command(name="عمل", aliases=["work"])
async def فلوس_عمل(ctx):
    """!فلوس عمل - شغل واكسب فلوس"""
    uid = ctx.author.id
    g = ctx.guild.id
    bal = get_balance(g, uid)
    last = spam_cache.get(f"work_{uid}")
    now = time.time()
    if last and now - last < 3600:
        remaining = int(3600 - (now - last))
        m = remaining // 60
        await ctx.send(f"⏰ تعبنا! ارتاح {m} دقيقة وجرب again.")
        return
    jobs = ["طباخ 🍳", "مبرمج 💻", "معلم 📚", "سواق 🚗", "طبيب 👨‍⚕️", "محامي ⚖️", "مهندس 👷", "رسام 🎨"]
    job = random.choice(jobs)
    amount = random.randint(50, 200)
    bal["cash"] += amount
    spam_cache[f"work_{uid}"] = now
    save_data()
    await ctx.send(f"💼 **عملت كـ {job}** وكسبت **${amount:,}** 💵")

@فلوس.command(name="سرقة", aliases=["rob"])
async def فلوس_سرقة(ctx, member: discord.Member):
    """!فلوس سرقة @عضو - سرقة عضو"""
    if member.id == ctx.author.id:
        await ctx.send("❌ تسرق نفسك؟! 😂")
        return
    if member.bot:
        await ctx.send("❌ البوت ما عنده فلوس.")
        return
    g = ctx.guild.id
    target_bal = get_balance(g, member.id)
    if target_bal["cash"] < 50:
        await ctx.send(f"❌ {member.mention} ما عنده فلوس.")
        return
    uid = ctx.author.id
    last = spam_cache.get(f"rob_{uid}")
    now = time.time()
    if last and now - last < 300:
        await ctx.send("⏰ انتظر 5 دقائق بين كل سرقة.")
        return
    success = random.random() < 0.4
    author_bal = get_balance(g, uid)
    if success:
        stolen = random.randint(10, min(target_bal["cash"], 200))
        target_bal["cash"] -= stolen
        author_bal["cash"] += stolen
        spam_cache[f"rob_{uid}"] = now
        save_data()
        await ctx.send(f"🦹 **سرقة ناجحة!** سرقت **${stolen}** من {member.mention} 💀")
    else:
        fine = random.randint(20, 100)
        author_bal["cash"] = max(0, author_bal["cash"] - fine)
        spam_cache[f"rob_{uid}"] = now
        save_data()
        await ctx.send(f"🚔 **فشلت السرقة!** الشرطة غرمتك **${fine}** 😂")

@فلوس.command(name="تحويل", aliases=['transfer', 'pay'])
async def فلوس_تحويل(ctx, member: discord.Member, amount: int):
    """!فلوس تحويل @عضو <مبلغ> - تحويل فلوس"""
    if amount < 1:
        await ctx.send("❌ المبلغ أقل من 1.")
        return
    g = ctx.guild.id
    author_bal = get_balance(g, ctx.author.id)
    if author_bal["cash"] < amount:
        await ctx.send("❌ ما عندك كاش كافي.")
        return
    target_bal = get_balance(g, member.id)
    author_bal["cash"] -= amount
    target_bal["cash"] += amount
    save_data()
    await ctx.send(f"💸 **تم التحويل!** حولت **${amount:,}** لـ {member.mention} ✅")

@فلوس.command(name="قمار", aliases=['gamble', 'bet'])
async def فلوس_قمار(ctx, amount: str):
    """!فلوس قمار <مبلغ/كل> - قمار"""
    g = ctx.guild.id
    bal = get_balance(g, ctx.author.id)
    if amount.lower() == "كل":
        bet = bal["cash"]
    else:
        try:
            bet = int(amount)
        except ValueError:
            await ctx.send("❌ اكتب رقم صحيح أو 'كل'.")
            return
    if bet < 1 or bet > bal["cash"]:
        await ctx.send("❌ ما عندك كاش كافي.")
        return
    roll = random.randint(1, 100)
    if roll <= 40:
        bal["cash"] -= bet
        save_data()
        await ctx.send(f"🎰 **خسرت!** خسرت **${bet:,}** 💀 (لفة: {roll})")
    elif roll <= 75:
        bal["cash"] += bet
        save_data()
        await ctx.send(f"🎰 **فزت!** كسبت **${bet:,}** 🎉 (لفة: {roll})")
    else:
        win = bet * 2
        bal["cash"] += win
        save_data()
        await ctx.send(f"🎰 **جاكبوت!** كسبت **${win:,}** 🔥🔥 (لفة: {roll})")

@فلوس.command(name="روليت", aliases=['roulette'])
async def فلوس_روليت(ctx, bet: int):
    """!فلوس روليت <مبلغ> - روليت تفاعلية"""
    g = ctx.guild.id
    bal = get_balance(g, ctx.author.id)
    if bet < 10:
        await ctx.send("❌ الحد الأدنى 10$")
        return
    if bet > bal["cash"]:
        await ctx.send(f"❌ ما عندك كاش كافي! رصيدك: ${bal['cash']:,}")
        return

    embed = discord.Embed(title="🎰 روليت كازينو", description=f"رهان: **${bet:,}**\nدور: {ctx.author.mention}", color=0x9B59B6)
    embed.add_field(name="🎯 اركب على:", value="🔴 أحمر | ⚫ أسود | 🟢 أخضر", inline=False)
    msg = await ctx.send(embed=embed, view=None)

    from discord.ui import Button, View
    class روليتCasino(View):
        def __init__(self):
            super().__init__(timeout=30)
            self.bet = bet
            self.user_id = ctx.author.id
            self.balance = bal
            self.msg = msg

        async def interaction_check(self, interaction):
            return interaction.user.id == self.user_id

        async def on_timeout(self):
            for child in self.children:
                child.disabled = True
            await self.msg.edit(view=self)

    await ctx.send("🎰 الروليت جاهزة! جرب الأمر: `!فلوس روليت 100`")

@فلوس.command(name="متجر", aliases=["shop"])
async def فلوس_متجر(ctx):
    """!فلوس متجر - عرض المتجر"""
    embed = discord.Embed(title="🛒 المتجر", color=0x9B59B6)
    for key, item in shop_items.items():
        if item["type"] == "role":
            role = ctx.guild.get_role(item.get("role_id"))
            role_name = role.mention if role else item["name"]
        else:
            role_name = item["name"]
        embed.add_field(name=f"{item['name']}", value=f"💰 ${item['price']:,}", inline=False)
    embed.add_field(name="`!فلوس اشتري <شي>`", value="لشراء شيء", inline=False)
    await ctx.send(embed=embed)

@فلوس.command(name="اشتري", aliases=["buy"])
async def فلوس_اشتري(ctx, *, item_name: str):
    """!فلوس اشتري <اسم الشي> - شراء من المتجر"""
    g = ctx.guild.id
    bal = get_balance(g, ctx.author.id)
    item = None
    for key, it in shop_items.items():
        if item_name.lower() in it["name"].lower() or item_name.lower() in key.lower():
            item = it
            break
    if not item:
        await ctx.send("❌ هذا الشي مو موجود في المتجر.")
        return
    if bal["cash"] < item["price"]:
        await ctx.send(f"❌ محتاج **${item['price']:,}** عندك **${bal['cash']:,}**")
        return
    bal["cash"] -= item["price"]
    if item["type"] == "custom":
        if "nick" in item["name"].lower():
            await ctx.send(f"✅ تم الشراء! أرسل اسمك الجديد: (اكتب خلال 30 ثانية)")
            try:
                msg = await bot.wait_for("message", timeout=30, check=lambda m: m.author == ctx.author and m.channel == ctx.channel)
                await ctx.author.edit(nick=msg.content[:32])
                await ctx.send(f"✏️ تم تغيير اسمك إلى **{msg.content[:32]}**")
            except asyncio.TimeoutError:
                await ctx.send("⏰ انتهى الوقت.")
                bal["cash"] += item["price"]
        elif "لون" in item["name"]:
            await ctx.send(f"✅ تم الشراء! أرسل كود اللون (hex):")
            try:
                msg = await bot.wait_for("message", timeout=30, check=lambda m: m.author == ctx.author and m.channel == ctx.channel)
                color = discord.Color(int(msg.content.strip("#"), 16))
                role = await ctx.guild.create_role(name=f"🎨 {ctx.author.name}", color=color)
                await ctx.author.add_roles(role)
                await ctx.send(f"🎨 تم إنشاء رتبة ملونة لك!")
            except:
                await ctx.send("❌ خطأ في اللون.")
                bal["cash"] += item["price"]
    elif item["type"] == "role" and item.get("role_id"):
        role = ctx.guild.get_role(item["role_id"])
        if role:
            await ctx.author.add_roles(role)
            await ctx.send(f"✅ تم شراء {item['name']}! 🎉")
    save_data()

@فلوس.command(name="متجر_اضافة", aliases=["shopadd"])
@commands.has_permissions(administrator=True)
async def فلوس_متجر_اضافة(ctx, key: str, name: str, price: int, item_type: str = "custom", role_id: int = 0):
    """!فلوس متجر_اضافة <مفتاح> <اسم> <سعر> <نوع> <رول_ايدي> - إضافة منتج"""
    shop_items[key] = {"name": name, "price": price, "type": item_type}
    if role_id:
        shop_items[key]["role_id"] = role_id
    save_data()
    await ctx.send(f"✅ تم إضافة {name} إلى المتجر")

@فلوس.command(name="توب", aliases=['leaderboard', 'اغنى'])
async def فلوس_توب(ctx):
    """أغنى 10 أعضاء"""
    g = ctx.guild.id
    data = economy_data.get(g, {})
    if not data:
        await ctx.send("📊 لا يوجد بيانات.")
        return
    sorted_users = sorted(data.items(), key=lambda x: x[1]["cash"] + x[1]["bank"], reverse=True)[:10]
    embed = discord.Embed(title="🏆 أغنى 10 أعضاء", color=0xF1C40F)
    for i, (uid, d) in enumerate(sorted_users, 1):
        member = ctx.guild.get_member(uid)
        name = member.display_name if member else f"ID:{uid}"
        total = d["cash"] + d["bank"]
        embed.add_field(name=f"{i}. {name}", value=f"💰 ${total:,}", inline=False)
    await ctx.send(embed=embed)

# ════════════════════════════════════════
# نظام AFK 💤
# ════════════════════════════════════════

@bot.hybrid_command(name="افك", aliases=['afk', 'غياب'])
async def افك(ctx, *, reason="مشغول حالياً"):
    """!افك <سبب> - ضبط AFK"""
    afk_users[ctx.author.id] = reason
    try:
        await ctx.author.edit(nick=f"[AFK] {ctx.author.display_name}")
    except:
        pass
    await ctx.send(f"💤 **{ctx.author.display_name}** غياب: {reason}")

# ════════════════════════════════════════
# نظام الإقتراحات 📋
# ════════════════════════════════════════

@bot.group(name="اقتراحات", aliases=['suggest', 'suggestion'], invoke_without_command=True)
@commands.has_permissions(administrator=True)
async def اقتراحات(ctx):
    """إعدادات نظام الاقتراحات"""
    embed = discord.Embed(title="📋 نظام الاقتراحات", color=0x3498DB)
    embed.add_field(name="`!اقتراحات قناة #قناة`", value="تعيين قناة الاقتراحات", inline=False)
    await ctx.send(embed=embed)

@اقتراحات.command(name="قناة")
async def اقتراحات_قناة(ctx, channel: discord.TextChannel):
    """تعيين قناة الاقتراحات"""
    g = ctx.guild.id
    suggestion_config[g] = {"channel": channel.id}
    save_data()
    await ctx.send(f"✅ تم تعيين قناة الاقتراحات: {channel.mention}")

@bot.command(name="اقترح", aliases=["propose"])
async def اقترح(ctx, *, suggestion: str):
    """!اقترح <نص> - تقديم اقتراح"""
    g = ctx.guild.id
    config = suggestion_config.get(g)
    if not config or not config.get("channel"):
        await ctx.send("❌ الإدارة ما فعّلت نظام الاقتراحات.")
        return
    ch = bot.get_channel(int(config["channel"]))
    if not ch:
        await ctx.send("❌ قناة الاقتراحات غير موجودة.")
        return
    embed = discord.Embed(title="💡 اقتراح جديد", description=suggestion, color=0x3498DB, timestamp=datetime.now(timezone.utc))
    embed.set_author(name=ctx.author.display_name, icon_url=ctx.author.display_avatar.url)
    embed.add_field(name="🆔 الحالة", value="🟢 قيد المراجعة", inline=False)
    msg = await ch.send(embed=embed)
    await msg.add_reaction("👍")
    await msg.add_reaction("👎")
    await ctx.send(f"✅ تم إرسال اقتراحك إلى {ch.mention}")

# ════════════════════════════════════════
# نظام الرتب التفاعلية 🎭
# ════════════════════════════════════════

@bot.group(name="رتب_تفاعلية", aliases=['reactionrole', 'rr'], invoke_without_command=True)
@commands.has_permissions(administrator=True)
async def رتب_تفاعلية(ctx):
    """إعداد الرتب التفاعلية"""
    embed = discord.Embed(title="🎭 الرتب التفاعلية", color=0x9B59B6)
    embed.add_field(name="`!رتب_تفاعلية اضافة #قناة <رسالة ايدي> ✅ @رتبة`", value="إضافة رتبة تفاعلية", inline=False)
    embed.add_field(name="`!رتب_تفاعلية ازالة`", value="حذف رتبة تفاعلية", inline=False)
    embed.add_field(name="`!رتب_تفاعلية قائمة`", value="عرض الرتب التفاعلية", inline=False)
    await ctx.send(embed=embed)

@رتب_تفاعلية.command(name="اضافة")
async def رتب_تفاعلية_اضافة(ctx, channel: discord.TextChannel, message_id: int, emoji: str, role: discord.Role):
    """إضافة رتبة تفاعلية (رد فعل يختار رتبة)"""
    try:
        msg = await channel.fetch_message(message_id)
        g = ctx.guild.id
        rr = reaction_role_config.setdefault(g, {})
        key = f"{channel.id}_{message_id}"
        rr[key] = {"channel": channel.id, "message": message_id, "emoji": emoji, "role": role.id}
        save_data()
        await msg.add_reaction(emoji)
        await ctx.send(f"✅ تم إضافة {role.mention} مع {emoji} في {channel.mention}")
    except:
        await ctx.send("❌ ما لقيت الرسالة. تأكد من ID الرسالة والقناة.")

@رتب_تفاعلية.command(name="ازالة")
async def رتب_تفاعلية_ازالة(ctx, channel: discord.TextChannel, message_id: int):
    """حذف رتبة تفاعلية"""
    g = ctx.guild.id
    rr = reaction_role_config.get(g, {})
    key = f"{channel.id}_{message_id}"
    if key in rr:
        del rr[key]
        save_data()
        await ctx.send(f"✅ تم إزالة الرتبة التفاعلية.")
    else:
        await ctx.send("❌ ما لقيت الرتبة التفاعلية.")

@رتب_تفاعلية.command(name="قائمة")
async def رتب_تفاعلية_قائمة(ctx):
    """عرض الرتب التفاعلية"""
    g = ctx.guild.id
    rr = reaction_role_config.get(g, {})
    if not rr:
        await ctx.send("📋 لا يوجد رتب تفاعلية.")
        return
    embed = discord.Embed(title="🎭 الرتب التفاعلية", color=0x9B59B6)
    for key, data in rr.items():
        role = ctx.guild.get_role(data["role"])
        ch = bot.get_channel(data["channel"])
        embed.add_field(name=f"{data['emoji']} في {ch.mention if ch else '?'}", value=role.mention if role else "❌", inline=False)
    await ctx.send(embed=embed)

@bot.event
async def on_raw_reaction_add(payload):
    if payload.user_id == bot.user.id:
        return
    g = payload.guild_id
    rr = reaction_role_config.get(g, {})
    key = f"{payload.channel_id}_{payload.message_id}"
    if key in rr and str(payload.emoji) == rr[key]["emoji"]:
        guild = bot.get_guild(g)
        if guild:
            role = guild.get_role(rr[key]["role"])
            member = guild.get_member(payload.user_id)
            if role and member:
                try:
                    await member.add_roles(role, reason="رتبة تفاعلية")
                except:
                    pass

@bot.event
async def on_raw_reaction_remove(payload):
    if payload.user_id == bot.user.id:
        return
    g = payload.guild_id
    rr = reaction_role_config.get(g, {})
    key = f"{payload.channel_id}_{payload.message_id}"
    if key in rr and str(payload.emoji) == rr[key]["emoji"]:
        guild = bot.get_guild(g)
        if guild:
            role = guild.get_role(rr[key]["role"])
            member = guild.get_member(payload.user_id)
            if role and member:
                try:
                    await member.remove_roles(role, reason="رتبة تفاعلية")
                except:
                    pass

# ════════════════════════════════════════
# نظام الأنشطة 🎵 (Watch Together, YouTube, Chess)
# ════════════════════════════════════════

@bot.group(name="انشطة", aliases=['activities', 'معا'], invoke_without_command=True)
async def انشطة(ctx):
    """🎮 قائمة الأنشطة الجماعية في الرومات الصوتية"""
    embed = discord.Embed(title="🎮 الأنشطة الجماعية", color=0x9B59B6)
    embed.add_field(name="`!انشطة يوتيوب`", value="🎬 مشاهدة يوتيوب معاً", inline=False)
    embed.add_field(name="`!انشطة نتفلكس`", value="🎞️ مشاهدة نتفلكس معاً", inline=False)
    embed.add_field(name="`!انشطة شطرنج`", value="♟️ لعب شطرنج معاً", inline=False)
    embed.add_field(name="`!انشطة داما`", value="🔴 لعب داما (Checkers)", inline=False)
    embed.add_field(name="`!انشطة بطاقات`", value="🃏 لعب بطاقات", inline=False)
    embed.add_field(name="`!انشطة بازل`", value="🧩 ألعاب جماعية", inline=False)
    embed.add_field(name="`!انشطة فورتنايت`", value="🎯 لعب Fortnite معاً", inline=False)
    embed.add_field(name="`!انشطة ماينكرافت`", value="⛏️ لعب Minecraft", inline=False)
    embed.add_field(name="`!انشطة ببجي`", value="🔫 PUBG Mobile معاً", inline=False)
    embed.set_footer(text="لازم تكون في روم صوتي")
    await ctx.send(embed=embed)

async def start_activity(ctx, activity_id):
    if not ctx.author.voice or not ctx.author.voice.channel:
        await ctx.send("❌ لازم تكون في روم صوتي.")
        return
    vc = ctx.author.voice.channel
    try:
        invite = await vc.create_invite(target_type=discord.InviteTarget.embedded_application, target_application_id=activity_id, max_age=0)
        embed = discord.Embed(title="✅ تم!", color=0x2ECC71)
        embed.description = f"اضغط على الرابط عشان تنضم:\n{invite.url}"
        await ctx.send(embed=embed)
    except discord.Forbidden:
        await ctx.send("❌ البوت يحتاج صلاحية **Create Invite**.")

ACTIVITIES = {
    "يوتيوب": 880218394199220334,
    "youtube": 880218394199220334,
    "نتفلكس": 880218832743055411,
    "netflix": 880218832743055411,
    "شطرنج": 832012774040141854,
    "chess": 832012774040141854,
    "داما": 832013003968348200,
    "checkers": 832013003968348200,
    "بطاقات": 839990762236514324,
    "cards": 839990762236514324,
    "بازل": 879863686565621790,
    "puzzle": 879863686565621790,
    "فورتنايت": 832025144389533716,
    "fortnite": 832025144389533716,
    "ماينكرافت": 832012586023256104,
    "minecraft": 832012586023256104,
    "ببجي": 832025157657165855,
    "pubg": 832025157657165855,
}

@انشطة.command(name="يوتيوب", aliases=["youtube"])
async def انشطة_يوتيوب(ctx):
    await start_activity(ctx, 880218394199220334)

@انشطة.command(name="نتفلكس", aliases=["netflix"])
async def انشطة_نتفلكس(ctx):
    await start_activity(ctx, 880218832743055411)

@انشطة.command(name="شطرنج", aliases=["chess"])
async def انشطة_شطرنج(ctx):
    await start_activity(ctx, 832012774040141854)

@انشطة.command(name="داما", aliases=["checkers"])
async def انشطة_داما(ctx):
    await start_activity(ctx, 832013003968348200)

@انشطة.command(name="بطاقات", aliases=["cards"])
async def انشطة_بطاقات(ctx):
    await start_activity(ctx, 839990762236514324)

@انشطة.command(name="بازل", aliases=["puzzle"])
async def انشطة_بازل(ctx):
    await start_activity(ctx, 879863686565621790)

@انشطة.command(name="فورتنايت", aliases=["fortnite"])
async def انشطة_فورتنايت(ctx):
    await start_activity(ctx, 832025144389533716)

@انشطة.command(name="ماينكرافت", aliases=["minecraft"])
async def انشطة_ماينكرافت(ctx):
    await start_activity(ctx, 832012586023256104)

@انشطة.command(name="ببجي", aliases=["pubg"])
async def انشطة_ببجي(ctx):
    await start_activity(ctx, 832025157657165855)

# ════════════════════════════════════════
# نظام الأوامر المخصصة 🤖
# ════════════════════════════════════════

custom_commands = {}

@bot.group(name="امر", aliases=['cmd', 'custom'], invoke_without_command=True)
@commands.has_permissions(administrator=True)
async def امر(ctx):
    """🤖 الأوامر المخصصة"""
    embed = discord.Embed(title="🤖 الأوامر المخصصة", color=0x2ECC71)
    embed.add_field(name="`!امر جديد <اسم> <رد>`", value="إنشاء أمر مخصص جديد", inline=False)
    embed.add_field(name="`!امر حذف <اسم>`", value="حذف أمر مخصص", inline=False)
    embed.add_field(name="`!امر قائمة`", value="عرض الأوامر المخصصة", inline=False)
    await ctx.send(embed=embed)

@امر.command(name="جديد", aliases=['add', 'create'])
async def امر_جديد(ctx, cmd_name: str, *, response: str):
    """!امر جديد <اسم> <رد> - إنشاء أمر مخصص"""
    g = ctx.guild.id
    cmds = custom_commands.setdefault(g, {})
    if cmd_name.startswith("!"):
        cmd_name = cmd_name[1:]
    if cmd_name in ["امر", "cmd", "custom", "say", "setup", "log", "حماية", "سكرتي", "لعبة", "شات", "اغاني", "فلوس", "مستوى", "افك", "اقتراحات", "اقترح", "رتب_تفاعلية", "انشطة", "ترحيب", "روم", "جيفت", "تصويت", "سنايب", "تذكير", "حقيقه", "اقتباس", "عكس", "رمز", "تقيم", "مؤقت", "حساب", "تاريخ", "بين", "بصمة", "تبرع", "رابط", "جودة"]:
        await ctx.send(f"❌ الأمر `{cmd_name}` محجوز.")
        return
    cmds[cmd_name] = response
    save_data()
    await ctx.send(f"✅ تم إنشاء الأمر `!{cmd_name}` ✅")

@امر.command(name="حذف", aliases=['remove', 'delete'])
async def امر_حذف(ctx, cmd_name: str):
    """!امر حذف <اسم> - حذف أمر مخصص"""
    g = ctx.guild.id
    cmds = custom_commands.get(g, {})
    if cmd_name.startswith("!"):
        cmd_name = cmd_name[1:]
    if cmd_name not in cmds:
        await ctx.send(f"❌ الأمر `{cmd_name}` غير موجود.")
        return
    del cmds[cmd_name]
    save_data()
    await ctx.send(f"✅ تم حذف الأمر `!{cmd_name}` ✅")

@امر.command(name="قائمة", aliases=['list', 'all'])
async def امر_قائمة(ctx):
    """!امر قائمة - عرض الأوامر المخصصة"""
    g = ctx.guild.id
    cmds = custom_commands.get(g, {})
    if not cmds:
        await ctx.send("📋 لا يوجد أوامر مخصصة.")
        return
    embed = discord.Embed(title=f"🤖 الأوامر المخصصة ({len(cmds)})", color=0x2ECC71)
    for name, response in sorted(cmds.items())[:20]:
        short = response[:40] + "..." if len(response) > 40 else response
        embed.add_field(name=f"`!{name}`", value=short, inline=False)
    await ctx.send(embed=embed)

# ── معالجة الأوامر المخصصة في on_message ──
# (مضمنة في نهاية on_message عبر process_commands)

# ════════════════════════════════════════
# نظام إحصائيات السيرفر 📊
# ════════════════════════════════════════

stats_cache = {}
stats_config = {}

@bot.group(name="احصائيات", aliases=['stats', 'statistics'], invoke_without_command=True)
async def احصائيات(ctx):
    """📊 عرض إحصائيات السيرفر"""
    guild = ctx.guild
    now = datetime.now(timezone.utc)
    embed = discord.Embed(title=f"📊 إحصائيات {guild.name}", color=0x3498DB, timestamp=now)
    if guild.icon:
        embed.set_thumbnail(url=guild.icon.url)

    total = guild.member_count
    humans = sum(1 for m in guild.members if not m.bot)
    bots = total - humans
    online = sum(1 for m in guild.members if m.status != discord.Status.offline)

    embed.add_field(name="👥 الأعضاء", value=f"المجموع: {total}\nبشر: {humans}\nبوتات: {bots}\nأونلاين: {online}", inline=True)
    embed.add_field(name="💬 الرومات", value=f"نصية: {len(guild.text_channels)}\nصوتية: {len(guild.voice_channels)}\nفئات: {len(guild.categories)}", inline=True)
    embed.add_field(name="🎭 الرتب", value=len(guild.roles), inline=True)
    embed.add_field(name="👑 المالك", value=guild.owner.mention, inline=True)
    embed.add_field(name="📅 إنشاء السيرفر", value=guild.created_at.strftime("%Y-%m-%d"), inline=True)
    embed.add_field(name="🆔 ID", value=guild.id, inline=True)

    # Active today
    active_today = sum(1 for uid, ts in spam_cache.items() if isinstance(uid, int) and now.timestamp() - ts < 86400)
    embed.add_field(name="📈 نشاط اليوم", value=f"{active_today} عضو نشط", inline=False)

    # Voice
    voice_count = sum(1 for ch in guild.voice_channels if len(ch.members) > 0)
    voice_total = sum(len(ch.members) for ch in guild.voice_channels)
    embed.add_field(name="🔊 الصوت", value=f"{voice_count} روم نشط | {voice_total} شخص", inline=True)

    # Boost
    boost_level = guild.premium_tier
    boost_count = guild.premium_subscription_count
    embed.add_field(name="🚀 البوست", value=f"المستوى: {boost_level}\nالعدد: {boost_count}", inline=True)

    await ctx.send(embed=embed)

@احصائيات.command(name="عضو", aliases=["member"])
async def احصائيات_عضو(ctx, member: discord.Member = None):
    """!احصائيات عضو @عضو - إحصائيات العضو"""
    if not member:
        member = ctx.author
    embed = discord.Embed(title=f"📊 إحصائيات {member.display_name}", color=member.color, timestamp=datetime.now(timezone.utc))
    embed.set_thumbnail(url=member.display_avatar.url)
    embed.add_field(name="🆔 ID", value=member.id, inline=True)
    embed.add_field(name="📅 انضم للسيرفر", value=member.joined_at.strftime("%Y-%m-%d") if member.joined_at else "?", inline=True)
    embed.add_field(name="📅 انضم لدسكورد", value=member.created_at.strftime("%Y-%m-%d"), inline=True)
    embed.add_field(name="👑 أعلى رتبة", value=member.top_role.mention, inline=True)
    embed.add_field(name="🤖 بوت", value="نعم" if member.bot else "لا", inline=True)
    embed.add_field(name="🌐 الحالة", value=str(member.status).replace("dnd", "مشغول").replace("online", "متصل").replace("idle", "غير نشط").replace("offline", "غير متصل"), inline=True)
    if member.activity:
        embed.add_field(name="🎮 يلعب", value=member.activity.name, inline=False)

    # XP & Economy data
    g = ctx.guild.id
    xp = xp_data.get(g, {}).get(member.id, {"xp": 0, "level": 1})
    eco = economy_data.get(g, {}).get(member.id, {"cash": 0, "bank": 0})
    embed.add_field(name="⬆️ المستوى", value=f"{xp['level']} ({xp['xp']}XP)", inline=True)
    embed.add_field(name="💰 الفلوس", value=f"${eco['cash'] + eco['bank']:,}", inline=True)
    await ctx.send(embed=embed)

@احصائيات.command(name="رسائل", aliases=["messages"])
@commands.has_permissions(administrator=True)
async def احصائيات_رسائل(ctx, limit: int = 100):
    """!احصائيات رسائل <عدد> - إحصائيات آخر الرسائل"""
    await ctx.send("⏳ **جاري الإحصاء...**")
    msg_count = {}
    async for message in ctx.channel.history(limit=min(limit, 500)):
        if not message.author.bot:
            msg_count[message.author] = msg_count.get(message.author, 0) + 1
    if not msg_count:
        await ctx.send("📊 لا يوجد رسائل.")
        return
    sorted_msgs = sorted(msg_count.items(), key=lambda x: x[1], reverse=True)[:10]
    embed = discord.Embed(title=f"📊 أكثر {len(sorted_msgs)} أعضاء كتابة", color=0x3498DB)
    for i, (author, count) in enumerate(sorted_msgs, 1):
        embed.add_field(name=f"{i}. {author.display_name}", value=f"{count} رسالة", inline=False)
    await ctx.send(embed=embed)

bot.run(DISCORD_TOKEN)
