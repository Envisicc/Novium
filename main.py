import discord
from discord.ext import commands
import os
from threading import Thread
from flask import Flask
from datetime import timedelta
from upstash_redis.asyncio import Redis
print(f"DEBUG - URL: {os.getenv('UPSTASH_REDIS_REST_URL')}")
print(f"DEBUG - TOKEN: {os.getenv('UPSTASH_REDIS_REST_TOKEN')[:5]}...")

# --- Flask Web Server ---
app = Flask('')
@app.route('/')
def home(): return "Bot is alive!"
def run_web_server():
    app.run(host='0.0.0.0', port=int(os.environ.get("PORT", 8080)))
def keep_alive():
    Thread(target=run_web_server).start()

# --- Redis Database Setup ---
redis = Redis(
    url=os.getenv("UPSTASH_REDIS_REST_URL"),
    token=os.getenv("UPSTASH_REDIS_REST_TOKEN")
)

# --- Bot Setup ---
intents = discord.Intents.default()
intents.message_content = True
intents.reactions = True
intents.members = True
bot = commands.Bot(command_prefix="!", intents=intents)

@bot.event
async def on_ready():
    print(f'Logged in as {bot.user}')

# --- Error Handler ---
@bot.event
async def on_command_error(ctx, error):
    if isinstance(error, commands.MissingPermissions):
        await ctx.send(f"❌ You need the `{', '.join(error.missing_permissions)}` permission.")
    elif isinstance(error, commands.MemberNotFound):
        await ctx.send("❌ I couldn't find that user. @mention them.")
    elif isinstance(error, commands.MissingRequiredArgument):
        await ctx.send(f"❌ Missing argument: `{error.param.name}`.")
    else:
        await ctx.send(f"⚠️ Error: `{error}`")
        print(error)

# --- Database Helper ---
async def update_stat(user_id, action):
    await redis.hincrby(f"stats:{user_id}", action, 1)

# --- Moderation Commands ---
@bot.command()
@commands.has_permissions(kick_members=True)
async def warn(ctx, member: discord.Member, *, reason="No reason provided"):
    if member.bot: return
    
    warn_data = f"{ctx.author.id}|{reason}"
    await redis.rpush(f"warns:{member.id}", warn_data)
    await update_stat(ctx.author.id, "warn")
    
    total_warns = await redis.llen(f"warns:{member.id}")

    try:
        await member.send(f"You have been warned in {ctx.guild.name} for: {reason}")
    except:
        pass
        
    await ctx.send(f"⚠️ {member.mention} warned. Reason: {reason} (Total warns: {total_warns})")

@bot.command()
@commands.has_permissions(moderate_members=True)
async def mute(ctx, member: discord.Member, minutes: int = 10, *, reason="No reason provided"):
    if member.bot: return
    duration = timedelta(minutes=minutes)
    try:
        await member.timeout(duration, reason=reason)
        await update_stat(ctx.author.id, "mute")
        await ctx.send(f"🔇 {member.mention} muted for {minutes}m. Reason: {reason}")
    except:
        await ctx.send("❌ I can't mute this user. Check my role position.")

@bot.command()
@commands.has_permissions(kick_members=True)
async def kick(ctx, member: discord.Member, *, reason="No reason provided"):
    if member.bot: return
    try:
        await member.kick(reason=reason)
        await update_stat(ctx.author.id, "kick")
        await ctx.send(f"👢 {member.name} kicked. Reason: {reason}")
    except:
        await ctx.send("❌ I can't kick this user.")

@bot.command()
@commands.has_permissions(ban_members=True)
async def ban(ctx, member: discord.Member, *, reason="No reason provided"):
    if member.bot: return
    try:
        await member.ban(reason=reason)
        await update_stat(ctx.author.id, "ban")
        await ctx.send(f"🔨 {member.name} banned. Reason: {reason}")
    except:
        await ctx.send("❌ I can't ban this user.")

@bot.command()
async def ms(ctx, member: discord.Member = None):
    target = member or ctx.author
    
    stats = await redis.hgetall(f"stats:{target.id}")
    
    warns = stats.get("warn", 0) if stats else 0
    mutes = stats.get("mute", 0) if stats else 0
    kicks = stats.get("kick", 0) if stats else 0
    bans = stats.get("ban", 0) if stats else 0
    
    embed = discord.Embed(title=f"Mod Stats: {target.name}", color=discord.Color.blue())
    embed.add_field(name="Warns", value=warns, inline=True)
    embed.add_field(name="Mutes", value=mutes, inline=True)
    embed.add_field(name="Kicks", value=kicks, inline=True)
    embed.add_field(name="Bans", value=bans, inline=True)
    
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
                    print("Missing permissions for role assignment")

@bot.command()
async def ping(ctx):
    await ctx.send("Pong!")

if __name__ == "__main__":
    keep_alive()
    bot.run(os.getenv("DISCORD_TOKEN"))
