def text_prefix(bot, message):
    """Keep ? as the default and enable just !inicio in its game channel."""
    if message.guild is not None and message.content.rstrip().casefold() == "!inicio":
        hub = bot.get_cog("CentroToque")
        if hub and hub.allowed(message.guild) and hub.allows_public_game(message.channel):
            return "!"
    return "?"
