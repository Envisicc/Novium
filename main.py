import discord
from discord.ext import commands, tasks
import os
import json
import base64
import aiohttp
from threading import Thread
from flask import Flask
from datetime import timedelta

# --- Flask Web Server ---
app = Flask('')
@app.route('/')
def home(): return "Bot is alive!"
def run_web_server():
    app.run(host='0.0.0.0', port=int(os.environ.get("PORT", 8080)))
def keep_alive():
    Thread(target=run_web_server).start()

# --- GitHub Database Setup ---
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN")
GITHUB_REPO = "YourUsername/novium-db" # CHANGE THIS
GITHUB_BRANCH = "main"
DB_FILE = "data.json"

API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{DB_FILE}"
HEADERS = {
    "Authorization": f"token {GITHUB_TOKEN}",
    "Accept": "application/vnd.github.v3+json"
}

# The in-memory cache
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
                db_data = json.loads(content)
                print("Successfully loaded data from GitHub.")
            elif res.status == 404:
                print("No database file found on GitHub. Starting fresh.")
                db_data = {"stats": {}, "warns": {}}
            else:
                print(f"GitHub error: {res.status}")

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
    await sync_from_github() # Pull latest data on boot
    if not auto_sync.is_running():
        auto_sync.start()

@bot.event
async def on_command_error(ctx, error):
    if isinstance(error, commands.MissingPermissions):
        await ctx.send(f"❌ You need the `{', '.join(error.missing_permissions)}` permission.")
    elif isinstance(error, commands.MemberNotFound):
        await ctx.send("❌ I couldn't find that user. @mention them.")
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
    
    # 1. Update Stats (RAM)
    if mid not in db_data["stats"]:
        db_data["stats"][mid] = {"warn": 0, "mute": 0, "kick": 0, "ban": 0}
    db_data["stats"][mid]["warn"] += 1
    
    # 2. Update Warns (RAM)
    if uid not in db_data["warns"]:
        db_data["warns"][uid] = []
    db_data["warns"][uid].append({"mod": mid, "reason": reason})
    
    is_dirty = True # Mark for next GitHub sync
    
    try:
        await member.send(f"You have been warned in {ctx.guild.name} for: {reason}")
    except:
        pass
        
    await ctx.send(f"⚠️ {member.mention} warned. Reason: {reason} (Total warns: {len(db_data['warns'][uid])})")

@bot.command()
async def ms(ctx, member: discord.Member = None):
    target = member or ctx.author
    stats = db_data["stats"].get(str(target.id), {"warn": 0, "mute": 0, "kick": 0, "ban": 0})
    
    embed = discord.Embed(title=f"Mod Stats: {target.name}", color=discord.Color.blue())
    embed.add_field(name="Warns", value=stats["warn"], inline=True)
    embed.add_field(name="Mutes", value=stats["mute"], inline=True)
    embed.add_field(name="Kicks", value=stats["kick"], inline=True)
    embed.add_field(name="Bans", value=stats["ban"], inline=True)
    
    await ctx.send(embed=embed)

# (Add your mute, kick, ban, verify commands here, using the same RAM update method)

# --- Start Everything ---
if __name__ == "__main__":
    keep_alive()
    bot.run(os.getenv("DISCORD_TOKEN"))
