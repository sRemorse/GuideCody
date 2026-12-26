"""Who may do what. Every command, button, menu and pop-up goes through `allowed`."""

import discord

from guidecody_bot.embeds import FAILED, GuideEmbed


def allowed(interaction: discord.Interaction) -> bool:
    config = interaction.client.config
    return (interaction.guild_id == config.guild_id
            and isinstance(interaction.user, discord.Member)
            and interaction.user.get_role(config.role_id) is not None)


def is_owner(interaction: discord.Interaction) -> bool:
    """The owner still needs the role, so check `allowed` as well."""
    owner = interaction.client.config.owner_id or (interaction.guild and interaction.guild.owner_id)
    return interaction.user.id == owner


async def refuse(interaction: discord.Interaction) -> None:
    embed = GuideEmbed("No access", "You don't have the role for this bot.", FAILED)
    await interaction.response.send_message(embed=embed, ephemeral=True)


async def check(interaction: discord.Interaction) -> bool:
    if allowed(interaction):
        return True
    if interaction.type is not discord.InteractionType.autocomplete:
        await refuse(interaction)
    return False
