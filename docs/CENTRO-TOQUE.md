# Centro de Anime al Toque

Los miembros abren /inicio desde cualquier canal del servidor. Todas las pestañas se editan dentro de una sola respuesta que ve únicamente esa persona. !inicio también se puede usar en cualquier canal donde el bot pueda responder. Muestra un botón temporal que solo puede abrir quien escribió el comando. Al tocarlo, el botón se borra y el panel se abre en privado, sin DM. El atajo ?inicio mantiene su alcance en el canal de juegos. El equipo con Gestionar servidor puede publicar un único botón con ?publicarpanel fuera de #general. Los comandos viejos siguen disponibles y ?abrir abre un solo sobre.

## Configuración del bot

- !votos2025 muestra los diez ganadores publicados de la edición anterior.
- !votos2026 consulta los animes que ya recibieron votos y los lista en orden alfabético. Solo indica el número del primer lugar mientras no se complete el cierre oficial. Cuando cierre, muestra el anime ganador o todos los empatados en el primer lugar con sus votos. Las cuentas que votaron y los recuentos de los demás títulos no son públicos.
- !rankingahorcado consulta la clasificación oficial de la web y muestra el mes por defecto. La misma consulta permite cambiar a la semana o al histórico. Las dos consultas responden en el servidor, sin menciones ni DM.

- GUILD_ID identifica el Discord de Anime al Toque.
- BOT_CHANNEL_ID es el canal del bot. AAT_CARD_CHANNEL_ID lo reemplaza como destino para cartas y retos públicos entre miembros. Ni el canal general ni los hilos de general pueden recibirlos desde el panel. El bot necesita ver y escribir en el canal de juegos.
- AAT_HANGMAN_HUB_KEY compartida con PHP. Cargarla fuera del repositorio. Por compatibilidad el bot puede reutilizar AHORCADO_WEBHOOK_SECRET si el servidor web usa el mismo valor. La ruta por defecto es https://animealtoque.com/ahorcado/api/discord-hub.php. AAT_HANGMAN_HUB_URL permite cambiarla.
- GENERAL_CHANNEL_ID identifica #general. Ahí va un solo anuncio diario del Ahorcado, sin menciones. AHORCADO_REMINDER_HOUR_UY vale 20 por defecto. Los botones de resultado y ranking se abren en privado dentro del servidor. No hay avisos por DM ni una opción para activarlos. AHORCADO_SHARE_CHANNEL_ID, en cambio, solo se usa si se quiere dar formato a un resultado compartido en un canal separado de #general.
- AAT_HUB_STARTER_BLISTER vale 1 por defecto y entrega un sobre de relanzamiento por cuenta al registrar su primer reto del día. Para desactivarlo, usar 0.
- ORACLE_HISTORY_CHANNEL_IDS y ORACLE_RANK_CHANNEL_IDS eligen los canales públicos autorizados. No se leen DMs, hilos privados ni canales con lectura restringida. Ver ORACULO-HISTORIAL.md para el permiso de historial, el intent de contenido y Ollama.

## Premios y compatibilidad

La web oficial es la única fuente de la diaria de Ahorcado. La primera ejecución reconcilia el reto de hoy y de ayer, incluidos quienes lo terminaron sin adivinar, y consulta el total de días del mes directamente en la web. Los Toque points ya pagados por la diaria no se pagan otra vez. Las prácticas y los mensajes compartidos no pueden acreditar premios. Los puntos de la liga web no cambian. La misión mensual da un sobre trampa al completar el reto en siete días distintos del mes. La semanal Minijuegos acepta un Ahorcado verificado en lugar del voto semanal viejo y conserva el voto ya registrado.

La economía y los inventarios se mantienen. Las tablas del panel se crean al arrancar. Los efectos de cartas son visuales o de humor. No cambian permisos, roles ni silencian jugadores. El destinatario puede pausar la recepción. La cuota y el saldo se verifican antes de jugar. Si Discord rechaza la publicación se devuelve la copia.

## Pasada de verificación

1. Publicar primero el adaptador PHP y comprobar que devuelve el lote oficial autenticado, sin incluir usuarios de prueba reales en una publicación.
2. Respaldar la base del bot con SQLite (backup consistente) y actualizar el checkout del bot. Si el checkout del servidor tiene cambios locales, revisar el diff antes de integrar. No resetear los datos.
3. Reiniciar solo el proceso existente con PM2_HOME apuntando a la instancia de Anime al Toque. No lanzar otra copia del bot.
4. Con dos cuentas de prueba, abrir /inicio, crear/entrar a Impostor, abrir un sobre, tirar una carta y pausarla desde la otra cuenta. Terminar el Ahorcado con una cuenta de prueba, ver el premio en el bot y confirmar que actualizar no duplica el saldo. Probar el Oráculo en un canal habilitado y en uno restringido.
5. Confirmar que el panel es privado desde #general y que la única publicación del Ahorcado ahí es el anuncio diario. Configurar el canal de cartas por separado. Publicar el botón fijo es opcional.
