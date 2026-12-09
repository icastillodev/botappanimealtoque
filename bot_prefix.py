BANG_QUERIES = {"!inicio", "!votos2025", "!votos2026", "!rankingahorcado"}


def text_prefix(bot, message):
    """Keep ? as the default and allow only selected ! commands in the configured guild."""
    if message.guild is not None and message.content.rstrip().casefold() in BANG_QUERIES:
        hub = bot.get_cog("CentroToque")
        if hub and hub.allowed(message.guild):
            return "!"
    return "?"
