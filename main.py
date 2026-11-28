import discord
from discord.ext import commands, tasks
import os
import json
import base64
import aiohttp
import asyncio
import re
from threading import Thread
from flask import Flask
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# --- Flask Web Server for UptimeRobot ---
app = Flask('')
@app.route('/')
def home(): return "Bot is alive!"
def run_web_server():
    app.run(host='0.0.0.0', port=int(os.environ.get("PORT", 8080)))
def keep_alive():
    Thread(target=run_web_server).start()

# --- GitHub Database Setup ---
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN")
GITHUB_REPO = "Envisicc/novium-db"
GITHUB_BRANCH = "main"
DB_FILE = "data.json"

API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{DB_FILE}"
HEADERS = {
    "Authorization": f"token {GITHUB_TOKEN}",
    "Accept": "application/vnd.github.v3+json"
}

db_data = {"stats": {}, "warns": {}}
db_sha = None
is_dirty = False

async def sync_from_github():
    global db_data, db_sha
    async with aiohttp.ClientSession() as session:
        async with session.get(API_URL, headers=HEADERS) as res:
            if res.status == 200:
                data = await res.json()
                db_sha = data['sha']
                content = base64.b64decode(data['content']).decode('utf-8')
                loaded_data = json.loads(content)
                
                # Ensure the dictionary has the correct structure
                if not isinstance(loaded_data, dict):
                    loaded_data = {}
                if "stats" not in loaded_data:
                    loaded_data["stats"] = {}
                if "warns" not in loaded_data:
                    loaded_data["warns"] = {}
                    
                db_data = loaded_data
                print("Successfully loaded data from GitHub.")
            elif res.status == 404:
                db_data = {"stats": {}, "warns": {}}
                print("No data.json found. Starting fresh.")
            else:
                print(f"GitHub error loading data: {res.status}")

async def sync_to_github():
    global db_sha, is_dirty
    if not is_dirty: return
    
    async with aiohttp.ClientSession() as session:
        content_encoded = base64.b64encode(json.dumps(db_data, indent=4).encode('utf-8')).decode('utf-8')
        payload = {
            "message": "Automated bot data sync",
            "content": content_encoded,
            "branch": GITHUB_BRANCH
        }
        if db_sha:
            payload["sha"] = db_sha

        async with session.put(API_URL, headers=HEADERS, json=payload) as res:
            if res.status in [200, 201]:
                res_data = await res.json()
                db_sha = res_data['content']['sha']
                is_dirty = False
                print("Successfully synced data to GitHub.")
            else:
                print(f"Failed to sync to GitHub: {res.status}")

@tasks.loop(seconds=30)
async def auto_sync():
    await sync_to_github()

# --- Bot Setup ---
intents = discord.Intents.default()
intents.message_content = True
intents.reactions = True
intents.members = True
bot = commands.Bot(command_prefix="!", intents=intents)

@bot.event
async def on_ready():
    print(f'Logged in as {bot.user}')
    await sync_from_github()
    if not auto_sync.is_running():
        auto_sync.start()

@bot.event
async def on_command_error(ctx, error):
    if isinstance(error, commands.MissingPermissions):
        await ctx.send(f"❌ You need the `{', '.join(error.missing_permissions)}` permission.")
    elif isinstance(error, commands.MemberNotFound):
        await ctx.send("❌ I couldn't find that user. @mention them.")
    elif isinstance(error, commands.BadArgument):
        await ctx.send("❌ Invalid argument. Check the command usage.")
    else:
        await ctx.send(f"⚠️ Error: `{error}`")

# --- Moderation Commands ---
@bot.command()
@commands.has_permissions(kick_members=True)
async def warn(ctx, member: discord.Member, *, reason="No reason provided"):
    global is_dirty
    if member.bot: return
    
    uid = str(member.id)
    mid = str(ctx.author.id)
    
    if mid not in db_data["stats"]:
        db_data["stats"][mid] = {"warn": 0, "mute": 0, "kick": 0, "ban": 0}
    db_data["stats"][mid]["warn"] += 1
    
    if uid not in db_data["warns"]:
        db_data["warns"][uid] = []
    db_data["warns"][uid].append({"mod": mid, "reason": reason})
    
    is_dirty = True
    
    try:
        await member.send(f"You have been warned in {ctx.guild.name} for: {reason}")
    except:
        pass
        
    embed = discord.Embed(title="⚠️ User Warned", color=discord.Color.orange())
    embed.add_field(name="User", value=member.mention, inline=True)
    embed.add_field(name="Moderator", value=ctx.author.mention, inline=True)
    embed.add_field(name="Reason", value=reason, inline=False)
    embed.add_field(name="Total Warns", value=str(len(db_data['warns'][uid])), inline=False)
    await ctx.send(embed=embed)

@bot.command()
@commands.has_permissions(kick_members=True)
async def unwarn(ctx, member: discord.Member):
    global is_dirty
    uid = str(member.id)
    
    if uid in db_data["warns"] and len(db_data["warns"][uid]) > 0:
        db_data["warns"][uid].pop()
        is_dirty = True
        embed = discord.Embed(title="✅ Warning Removed", color=discord.Color.green())
        embed.add_field(name="User", value=member.mention, inline=True)
        embed.add_field(name="Remaining Warns", value=str(len(db_data['warns'][uid])), inline=True)
        await ctx.send(embed=embed)
    else:
        await ctx.send(f"❌ {member.mention} has no warnings to remove.")

@bot.command()
@commands.has_permissions(moderate_members=True)
async def mute(ctx, member: discord.Member, duration: str = "10m", *, reason="No reason provided"):
    global is_dirty
    if member.bot: return
    
    match = re.match(r"(\d+)([smhd])", duration.lower())
    if not match:
        await ctx.send("❌ Invalid duration. Use `10s`, `5m`, `1h`, or `1d`.")
        return
    
    amount = int(match.group(1))
    unit = match.group(2)
    
    seconds = 0
    if unit == 's': seconds = amount
    elif unit == 'm': seconds = amount * 60
    elif unit == 'h': seconds = amount * 3600
    elif unit == 'd': seconds = amount * 86400
    
    duration_text = f"{amount} {unit.replace('s', ' second').replace('m', ' minute').replace('h', ' hour').replace('d', ' day')}"
    if amount > 1:
        duration_text += "s"
        
    if ctx.guild.me.top_role <= member.top_role:
        await ctx.send("❌ I cannot mute this user because their highest role is above or equal to my highest role.")
        return

    muted_role = discord.utils.get(ctx.guild.roles, name="Muted")
    if not muted_role:
        muted_role = await ctx.guild.create_role(name="Muted", color=discord.Color.dark_gray(), reason="Mute role creation")
    
    # Force update permissions to ensure the role actually mutes them in all channels
    for channel in ctx.guild.channels:
        try:
            await channel.set_permissions(muted_role, send_messages=False, speak=False, add_reactions=False)
        except:
            pass

    try:
        await member.add_roles(muted_role, reason=reason)
        
        mid = str(ctx.author.id)
        if mid not in db_data["stats"]:
            db_data["stats"][mid] = {"warn": 0, "mute": 0, "kick": 0, "ban": 0}
        db_data["stats"][mid]["mute"] += 1
        is_dirty = True
        
        embed = discord.Embed(title="🔇 User Muted", color=discord.Color.red())
        embed.add_field(name="User", value=member.mention, inline=True)
        embed.add_field(name="Duration", value=duration_text, inline=True)
        embed.add_field(name="Moderator", value=ctx.author.mention, inline=True)
        embed.add_field(name="Reason", value=reason, inline=False)
        await ctx.send(embed=embed)
        
        if seconds > 0:
            await asyncio.sleep(seconds)
            if muted_role in member.roles:
                await member.remove_roles(muted_role, reason="Mute duration expired")
                
    except discord.Forbidden:
        await ctx.send("❌ I can't mute this user. Check my role hierarchy.")

@bot.command()
@commands.has_permissions(moderate_members=True)
async def unmute(ctx, member: discord.Member, *, reason="No reason provided"):
    if member.bot: return
    
    muted_role = discord.utils.get(ctx.guild.roles, name="Muted")
    if not muted_role or muted_role not in member.roles:
        await ctx.send(f"❌ {member.mention} is not muted.")
        return

    try:
        await member.remove_roles(muted_role, reason=reason)
        
        embed = discord.Embed(title="🔊 User Unmuted", color=discord.Color.green())
        embed.add_field(name="User", value=member.mention, inline=True)
        embed.add_field(name="Moderator", value=ctx.author.mention, inline=True)
        embed.add_field(name="Reason", value=reason, inline=False)
        await ctx.send(embed=embed)
    except discord.Forbidden:
        await ctx.send("❌ I don't have permission to remove the Muted role.")

@bot.command()
@commands.has_permissions(kick_members=True)
async def kick(ctx, member: discord.Member, *, reason="No reason provided"):
    global is_dirty
    if member.bot: return
    try:
        await member.kick(reason=reason)
        mid = str(ctx.author.id)
        if mid not in db_data["stats"]:
            db_data["stats"][mid] = {"warn": 0, "mute": 0, "kick": 0, "ban": 0}
        db_data["stats"][mid]["kick"] += 1
        is_dirty = True
        
        embed = discord.Embed(title="👢 User Kicked", color=discord.Color.red())
        embed.add_field(name="User", value=str(member), inline=True)
        embed.add_field(name="Moderator", value=ctx.author.mention, inline=True)
        embed.add_field(name="Reason", value=reason, inline=False)
        await ctx.send(embed=embed)
    except discord.Forbidden:
        await ctx.send("❌ I can't kick this user.")

@bot.command()
@commands.has_permissions(ban_members=True)
async def ban(ctx, member: discord.Member, *, reason="No reason provided"):
    global is_dirty
    if member.bot: return
    try:
        await member.ban(reason=reason)
        mid = str(ctx.author.id)
        if mid not in db_data["stats"]:
            db_data["stats"][mid] = {"warn": 0, "mute": 0, "kick": 0, "ban": 0}
        db_data["stats"][mid]["ban"] += 1
        is_dirty = True
        
        embed = discord.Embed(title="🔨 User Banned", color=discord.Color.dark_red())
        embed.add_field(name="User", value=str(member), inline=True)
        embed.add_field(name="Moderator", value=ctx.author.mention, inline=True)
        embed.add_field(name="Reason", value=reason, inline=False)
        await ctx.send(embed=embed)
    except discord.Forbidden:
        await ctx.send("❌ I can't ban this user.")

@bot.command()
@commands.has_permissions(ban_members=True)
async def unban(ctx, user_id: int, *, reason="No reason provided"):
    try:
        user = discord.Object(id=user_id)
        await ctx.guild.unban(user, reason=reason)
        
        embed = discord.Embed(title="✅ User Unbanned", color=discord.Color.green())
        embed.add_field(name="User ID", value=str(user_id), inline=True)
        embed.add_field(name="Moderator", value=ctx.author.mention, inline=True)
        embed.add_field(name="Reason", value=reason, inline=False)
        await ctx.send(embed=embed)
    except discord.NotFound:
        await ctx.send(f"❌ User with ID {user_id} is not banned.")
    except Exception as e:
        await ctx.send(f"❌ Error: {e}")

@bot.command()
async def ms(ctx, member: discord.Member = None):
    target = member or ctx.author
    stats = db_data["stats"].get(str(target.id), {"warn": 0, "mute": 0, "kick": 0, "ban": 0})
    
    embed = discord.Embed(title=f"📊 Mod Stats: {target.name}", color=discord.Color.blue())
    embed.add_field(name="Warns", value=stats["warn"], inline=True)
    embed.add_field(name="Mutes", value=stats["mute"], inline=True)
    embed.add_field(name="Kicks", value=stats["kick"], inline=True)
    embed.add_field(name="Bans", value=stats["ban"], inline=True)
    
    await ctx.send(embed=embed)

# --- Verification Feature ---
@bot.command()
@commands.has_permissions(administrator=True)
async def setup_verify(ctx):
    if ctx.author.bot: return
    embed = discord.Embed(
        title="Verification",
        description="React with ✅ to verify and gain access!",
        color=discord.Color.green()
    )
    msg = await ctx.send(embed=embed)
    await msg.add_reaction("✅")

@bot.event
async def on_raw_reaction_add(payload):
    if payload.member.bot: return
    if str(payload.emoji) == "✅":
        guild = bot.get_guild(payload.guild_id)
        if guild:
            role = discord.utils.get(guild.roles, name="Verified")
            if role:
                try:
                    await payload.member.add_roles(role)
                except discord.Forbidden:
                    pass

# --- Start Everything ---
if __name__ == "__main__":
    keep_alive()
    bot.run(os.getenv("DISCORD_TOKEN"))
