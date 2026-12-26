import os
import sys

import discord

from guidecody_bot.client import Config, GuideCodyBot
from guidecody_bot.manager import Manager


def main() -> None:
    missing = [name for name in ("DISCORD_TOKEN", "DISCORD_GUILD_ID", "DISCORD_ROLE_ID", "MANAGER_TOKEN")
               if not os.environ.get(name)]
    if missing:
        sys.exit(f"Set these in .env: {', '.join(missing)}")
    config = Config(guild_id=int(os.environ["DISCORD_GUILD_ID"]), role_id=int(os.environ["DISCORD_ROLE_ID"]),
                    owner_id=int(os.environ.get("DISCORD_OWNER_ID") or 0))
    manager = Manager(os.environ["MANAGER_URL"], os.environ["MANAGER_TOKEN"])
    try:
        GuideCodyBot(config, manager).run(os.environ["DISCORD_TOKEN"], root_logger=True)
    except discord.LoginFailure:
        sys.exit("Discord refused DISCORD_TOKEN. Copy it again from the bot's developer page.")


main()
