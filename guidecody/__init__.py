"""Guide Cody: one Terraria server at a time, vanilla or tModLoader."""


class GuideCodyError(Exception):
    """A problem worth showing to the person as-is, without a traceback."""


class PlayersOnline(GuideCodyError):
    """Going ahead would interrupt people who are playing."""

    def __init__(self, players: list[str]):
        super().__init__(f"People are playing: {', '.join(players)}.")
        self.players = players
