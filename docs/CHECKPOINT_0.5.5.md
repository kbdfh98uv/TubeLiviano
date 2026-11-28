# TubeLiviano 0.5.5 · checkpoint de desarrollo

Base de esta iteración: 3bb1c293160fc8878bbf47b337d772761a7c4f62. No es una publicación.

## Evidencia previa verificada

[Windows Actions, 27/11/2026](https://github.com/kbdfh98uv/TubeLiviano/actions/runs/46048492228), 20 ensayos por grupo, Windows Server 2022 x64 host ejecutando PE32, 16 GiB RAM, clips locales y audio dummy.

| Métrica (mediana / p95, ms) | 0.5.4 | 0.5.5 anterior |
| --- | ---: | ---: |
| yt-dlp moderno --version | 1784 / 1874 | 468,5 / 506 |
| Primer color 144p desde proceso | 582 / 656 | 603 / 621 |
| Primer color 240p desde proceso | 584 / 630 | 581,5 / 619 |
| Primer color 360p desde proceso | 589,5 / 650 | 598 / 653 |

El extractor extraído reduce el tiempo de arranque ~74%; no prueba menor latencia hasta audio/imagen en YouTube. Los clips no muestran una mejora uniforme. En docs/evidence/0.5.5/youtube-240.json la resolución duró 35833 ms y ambas peticiones multimedia devolvieron HTTP 403.

## Iteración actual

- Omitir libvlc_media_player_stop cuando no hay medio asignado (arranque nuevo, STOP ya completado). No eliminar parada de un medio activo.
- Una lectura de estadísticas por tick para progreso, prueba de caché y self-test, en lugar de hasta tres. Sin cambiar el búfer, formato ni intervalos de UI.
- Fixture sintético cuenta paradas para comprobar primera apertura, STOP, reapertura, sustitución y cierre.
- Benchmark Windows declara ABI de handles para Python de 64 bits, no cuenta informes ausentes/incompletos como éxitos y registra primer A/V estadístico. No equiparar audio dummy con sonido audible.
- CI compila el código actual en x86 y ejecuta fixture antes del A/B. Se registra SHA-256 del candidato. No reutiliza el EXE anterior.

**Pendiente:** verificar build y ejecución CI de esta iteración, luego medir el cambio. No hay cifras nuevas aún. No se altera XP, pero los imports y la ejecución en XP SP3/Atom siguen pendientes; no publicar ni declarar compatibilidad certificada. El repositorio conserva la rama main y su release 0.5.4 intactos.
