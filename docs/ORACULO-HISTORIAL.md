# Oráculo de Anime al Toque

Arrobá al bot con una pregunta en el mismo mensaje. Podés responderle a la respuesta con otra pregunta, sin volver a arrobarlo. Solo mantiene el hilo de quien inició la consulta. Los comentarios sueltos del chat no lo activan. Las respuestas a otro mensaje del bot se ignoran salvo que se configure un ocurrente texto fijo y sin menciones.

## Ejemplos

- `@AnimeBOTaltoque ¿quién habló más hoy?`
- `@AnimeBOTaltoque ¿quién escribió más esta semana en #general?`
- `@AnimeBOTaltoque ¿qué pasó con «la peli del finde» en el Discord?`
- `@AnimeBOTaltoque buscá en el historial de #general lo de la guerra de Konoha`
- Como respuesta a la consulta anterior, `¿y cuándo fue?`

El ranking cuenta mensajes normales y replies de personas. Excluye bots, webhooks, avisos automáticos y la consulta actual. Usa hora de Montevideo. Por defecto mira los últimos siete días. Los canales y límites se indican en cada respuesta. «Parcial» significa que el bot alcanzó un tope o que no pudo leer todo, así que no debe interpretarse como un ranking de todo el Discord.

El lore consulta la búsqueda de Discord en esos canales y cita mensajes originales. Si no hay evidencia suficiente, no inventa la respuesta. Si no se especifica tema, busca entre mensajes fijados. No hay exportación, base de datos de mensajes, entrenamiento, búsquedas externas ni un resumen automático de usuarios. Ollama recibe únicamente los fragmentos necesarios usando loopback. No se incluyen canales privados, canales con restricciones de lectura por rol o persona, canales NSFW, ni hilos.

## Configuración del bot

```dotenv
# GUILD_ID existente, no incluir secretos en Git.
ORACLE_HISTORY_CHANNEL_IDS=ID_GENERAL,ID_ANUNCIOS,ID_EVENTOS
ORACLE_RANK_CHANNEL_IDS=ID_GENERAL,ID_CHAT_DISCUSION
ORACLE_RANK_SCAN_PER_CHANNEL=500
ORACLE_HISTORY_MODEL=qwen2.5:3b
ORACLE_HISTORY_MODEL_TIMEOUT=42
ORACLE_CASUAL_REPLY=quiet
```

Usá IDs numéricos reales. `ORACLE_CASUAL_REPLY=quip` activa un chiste ocasional fuera del Oráculo sin usar IA. El bot necesita el intent Message Content y permiso de ver y leer historial en cada canal. El modelo de historial debe estar disponible en Ollama en `127.0.0.1:11434`. Si el modelo falla, el bot todavía puede mostrar enlaces relevantes y hacer el ranking.

## VPS

El bot corre con su `.venv` y una instancia PM2 aislada. No se administra con el PM2 compartido de otras apps ni se arranca en paralelo con `nohup`.

```bash
PM2_HOME="$HOME/.pm2-animealtoque" pm2 status bot-discord
PM2_HOME="$HOME/.pm2-animealtoque" pm2 logs bot-discord --lines 25
PM2_HOME="$HOME/.pm2-animealtoque" pm2 restart bot-discord
```

El cron de usuario restaura esa instancia después de arrancar el VPS. Para validar la lógica sin publicar mensajes, ejecutá `.venv/bin/python -m unittest tests.test_oracle_history`.
