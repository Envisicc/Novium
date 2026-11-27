import discord
from discord.ext import commands
import os
from threading import Thread
from flask import Flask

# --- 1. Setup Flask Web Server for the Pinger ---
app = Flask('')

@app.route('/')
def home():
    return "Bot is alive!"

def run_web_server():
    # Render provides a PORT environment variable, default to 8080
    port = int(os.environ.get("PORT", 8080))
    app.run(host='0.0.0.0', port=port)

def keep_alive():
    t = Thread(target=run_web_server)
    t.start()

# --- 2. Setup Discord Bot ---
intents = discord.Intents.default()
intents.message_content = True
intents.reactions = True
intents.members = True

bot = commands.Bot(command_prefix="!", intents=intents)

@bot.event
async def on_ready():
    print(f'Logged in as {bot.user}')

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
                    print("Error: Missing permissions.")

# --- 3. Start Everything ---
if __name__ == "__main__":
    keep_alive() # Start the web server thread
    bot.run(os.getenv("DISCORD_TOKEN")) # Start the bot
