# Banco editorial de la trivia

El banco del bot está en data/anime_trivia.json. Cada pregunta tiene serie, tema, enunciado q y una lista a. La primera respuesta de la lista es la que se muestra al cerrar una ronda sin ganador. Con exact=true solo cuentan las variantes listadas, ignorando mayúsculas, espacios y acentos. Seguí incluyendo los apodos y las traducciones habituales cuando no sean ambiguos.

Las preguntas editoriales son la fuente por defecto. AniList queda como complemento si se configura TRIVIA_USE_ANILIST=1 o se indica explícitamente TRIVIA_ANILIST_MIX. TRIVIA_USE_ANILIST=0 lo desactiva incluso con mezcla indicada. Los bancos personalizados que no tengan exact=true mantienen la coincidencia original.

Preferí preguntas que apunten a una sola respuesta y que alternen personajes, equipos, lugares, objetos, técnicas, películas y música. Evitá desenlaces, preguntas que ya contienen la respuesta y variantes que sean palabras sueltas demasiado comunes. Si varía entre doblajes o adaptaciones, aclaralo en la pregunta o aceptá las variantes pertinentes.

Referencias de control para algunas entradas:

- Paprika y el DC Mini en [Madhouse](https://madhouse.co.jp/english/works/movie_paprika/).
- Will y Elfaria en [la web oficial de Wistoria](https://wistoria-anime-en.com/).
- Senshi y Marcille en [Netflix Tudum](https://www.netflix.com/tudum/articles/delicious-in-dungeon-release-date-news).
- Qifrey en [la guía de lectura de Kodansha](https://kodansha.us/reading-guide-witch-hat-atelier-volume-1/).
- Gabimaru y su misión en [VIZ](https://www.viz.com/hell-s-paradise-jigokuraku), y Gesicht en [la ficha de Pluto](https://www.viz.com/pluto-urasawa-x-tezuka.html).
- Hachi y Nana en [VIZ](https://www.viz.com/nana).

Para validar el banco y una ronda simulada sin publicar en Discord, ejecutá python -m unittest tests.test_trivia_banco.
