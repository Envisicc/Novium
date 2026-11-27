import discord
from discord.ext import commands
import os
from threading import Thread
from flask import Flask
from datetime import timedelta
from motor.motor_asyncio import AsyncIOMotorClient

# --- Flask Web Server ---
app = Flask('')

@app.route('/')
def home():
    return "Bot is alive!"

def run_web_server():
    port = int(os.environ.get("PORT", 8080))
    app.run(host='0.0.0.0', port=port)

def keep_alive():
    t = Thread(target=run_web_server)
    t.start()

# --- Database Setup ---
MONGO_URI = os.getenv("MONGO_URI")
db_client = AsyncIOMotorClient(MONGO_URI)
db = db_client.discord_bot

# --- Bot Setup ---
intents = discord.Intents.default()
intents.message_content = True
intents.reactions = True
intents.members = True

bot = commands.Bot(command_prefix="!", intents=intents)

@bot.event
async def on_ready():
    print(f'Logged in as {bot.user}')

# --- Database Helper ---
async def update_stat(user_id, action):
    user_id = str(user_id)
    await db.stats.update_one(
        {"user_id": user_id},
        {"$inc": {action: 1}},
        upsert=True
    )

# --- Moderation Commands ---
@bot.command()
@commands.has_permissions(kick_members=True)
async def warn(ctx, member: discord.Member, *, reason="No reason provided"):
    if member.bot: return
    
    # Push warning to database
    await db.warnings.update_one(
        {"user_id": str(member.id)},
        {"$push": {"warns": {"mod": ctx.author.id, "reason": reason}}},
        upsert=True
    )
    
    await update_stat(ctx.author.id, "warn")
    
    # Get total warns for this user
    user_data = await db.warnings.find_one({"user_id": str(member.id)})
    total_warns = len(user_data.get("warns", []))

    try:
        await member.send(f"You have been warned in {ctx.guild.name} for: {reason}")
    except discord.Forbidden:
        pass
        
    await ctx.send(f"⚠️ {member.mention} has been warned. Reason: {reason} (Total warns: {total_warns})")

@bot.command()
@commands.has_permissions(moderate_members=True)
async def mute(ctx, member: discord.Member, minutes: int = 10, *, reason="No reason provided"):
    if member.bot: return
    duration = timedelta(minutes=minutes)
    try:
        await member.timeout(duration, reason=reason)
        await update_stat(ctx.author.id, "mute")
        await ctx.send(f"🔇 {member.mention} has been muted for {minutes} minutes. Reason: {reason}")
    except discord.Forbidden:
        await ctx.send("❌ I don't have permission to mute this user.")

@bot.command()
@commands.has_permissions(kick_members=True)
async def kick(ctx, member: discord.Member, *, reason="No reason provided"):
    if member.bot: return
    try:
        await member.kick(reason=reason)
        await update_stat(ctx.author.id, "kick")
        await ctx.send(f"👢 {member.name} has been kicked. Reason: {reason}")
    except discord.Forbidden:
        await ctx.send("❌ I don't have permission to kick this user.")

@bot.command()
@commands.has_permissions(ban_members=True)
async def ban(ctx, member: discord.Member, *, reason="No reason provided"):
    if member.bot: return
    try:
        await member.ban(reason=reason)
        await update_stat(ctx.author.id, "ban")
        await ctx.send(f"🔨 {member.name} has been banned. Reason: {reason}")
    except discord.Forbidden:
        await ctx.send("❌ I don't have permission to ban this user.")

@bot.command()
async def ms(ctx, member: discord.Member = None):
    target = member or ctx.author
    
    # Fetch stats from database
    stats = await db.stats.find_one({"user_id": str(target.id)})
    if not stats:
        stats = {"warn": 0, "mute": 0, "kick": 0, "ban": 0}
    
    embed = discord.Embed(title=f"Mod Stats: {target.name}", color=discord.Color.blue())
    embed.add_field(name="Warns", value=stats.get("warn", 0), inline=True)
    embed.add_field(name="Mutes", value=stats.get("mute", 0), inline=True)
    embed.add_field(name="Kicks", value=stats.get("kick", 0), inline=True)
    embed.add_field(name="Bans", value=stats.get("ban", 0), inline=True)
    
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
                    print("Error: Missing permissions to assign role.")

# --- Start Everything ---
if __name__ == "__main__":
    keep_alive()
    bot.run(os.getenv("DISCORD_TOKEN"))
