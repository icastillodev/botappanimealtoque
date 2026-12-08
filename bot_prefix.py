def text_prefix(bot, message):
    """Keep ? as the default and enable just !inicio in the configured guild."""
    if message.guild is not None and message.content.rstrip().casefold() == "!inicio":
        hub = bot.get_cog("CentroToque")
        if hub and hub.allowed(message.guild):
            return "!"
    return "?"
