# TubeLiviano 0.6.0 — desarrollo experimental

Base: [0.5.5 7a3551e](https://github.com/kbdfh98uv/TubeLiviano/commit/7a3551eeea3d3bb136f82da109e603d9203ca327). [CI 0.5.5 aprobada](https://github.com/kbdfh98uv/TubeLiviano/actions/runs/46169373074): 412 checks sintéticos sin fallo, 20/20 clips por perfil, extractor moderno 1532,5→471,5 ms frente a 0.5.4. Windows Server 2022, no XP ni YouTube real.

## Cambios

- Búsqueda directa repetida: reutiliza resultados visibles exactos durante 60 s, mismo límite, sin segundo proceso ni conexión. Reintentar omite la caché.
- Work: unión de resultados y URLs, evita reservar ambos buffers simultáneamente (aprox. 18,8 KiB por petición; 32 KiB se mantienen para las URLs).
- Revisión de RAM disponible después de extraer, antes de retener el proceso.
- Puente: cuatro búsquedas y dos resoluciones recientes en RAM, TTL 60 s no renovable. Una resolución solo se guarda al emitir primer bloque; no prueba A/V decodificado. Falla temprana de caché: un intento fresco. Reintentar fuerza consulta nueva.
- CI compara 0.5.5 recompilada con 0.6.0, mismo motor y clips; pruebas sintéticas de búsqueda, caché y Puente con FFmpeg local. No se cambia XP, perfiles, búfer ni TLS.

Pendiente: CI, auditoría de importaciones, pruebas XP SP3/Atom N270 512 MB, red real y reproducción YouTube. No hay nuevo EXE o ZIP publicado; no atribuir mejoras cuantitativas a esta rama hasta contar con mediciones.

## Puerta de calidad: 28/11/2026

[CI #1 0.6.0](https://github.com/kbdfh98uv/TubeLiviano/actions/runs/46170347316) compiló x86, pasó 412 controles sintéticos de VLC y 9 pruebas del Puente, pero falló 25 de 110 comprobaciones de integración GUI. No ejecutó el A/B. La causa final no está demostrada: el fixture no registró el extractor. [78b0a8a](https://github.com/kbdfh98uv/TubeLiviano/commit/78b0a8a788a6e5cfdec8e310990a7f33981c0d07) cambia solo el test: WM_SETTEXT/WM_GETTEXT verificado, WM_COMMAND/BN_CLICKED independiente de foco, diagnóstico del estado y del Job Object, sin deshabilitar el test ni modificar el frontend. [CI de corrección](https://github.com/kbdfh98uv/TubeLiviano/actions/runs/46170661356) pendiente. No continuar cambios productivos ni abrir PR hasta resolver.

### Línea base verificada (mediana / p95)

20 ensayos/grupo en [Windows Server 2022, 16 GiB](https://github.com/kbdfh98uv/TubeLiviano/actions/runs/46169373074). Clips locales, audio dummy y caché de OS no controlada. No extrapolar al Atom.

| Métrica | 0.5.4 | 0.5.5 | 0.6.0 |
| --- | ---: | ---: | ---: |
| Arranque extractor --version (ms) | 1532,5 / 3016 | 471,5 / 503 | pendiente |
| Primer color 144p (ms) | 505 / 654 | 578 / 633 | pendiente |
| Primer color 240p (ms) | 577 / 623 | 571,5 / 622 | pendiente |
| Primer color 360p (ms) | 577,5 / 613 | 582,5 / 645 | pendiente |
| Primer A/V estadístico 240p (ms) | 406 / 407 | 406 / 407 | pendiente |
| RSS pico extractor --version (MiB) | 43,8 / 44,1 | 37,0 / 37,4 | pendiente |
| RSS pico clip 240p (MiB) | 35,9 / 36,1 | 35,9 / 36,0 | pendiente |
| CPU media clip 240p (% de un núcleo) | 8,61 / 10,88 | 8,92 / 10,22 | pendiente |
| Resolución real 240p | sin datos | 35833 ms (n=1, no CI) | pendiente |
| Reproducción YouTube real | sin datos | HTTP 403 (n=1, no CI) | pendiente |

### A y B: diagnóstico histórico, no evidencia A/B

En docs/evidence/0.5.5/youtube-240.json: inicialización 65,6 ms, selector 1,7 ms, 5 peticiones de extracción registradas con 5017,6 + 9182,7 + 4646,8 + 4588,1 + 6527,7 ms hasta cabeceras; otras dos peticiones de medios devolvieron HTTP 403. DNS/TLS registrados suman 0 / 28,4 ms en las siete peticiones; las mediciones se anidan, no sumarlas como etapas exclusivas. Entorno concreto, sin 20 ensayos y sin causalidad del 403 demostrada. Clasificar por tipo de petición sin guardar URLs firmadas, medir descarga JS y descifrado por separado, distinguir reutilización del transporte y caché fría/caliente. Evaluar opciones oficiales de yt-dlp de una en una, conservar cliente predeterminado como referencia y respetar restricciones de acceso de YouTube. No paralelizar reintentos automáticamente sin medir carga, límites y cancelación; en Atom/512 MB puede ser contraproducente. No desactivar TLS ni usar cookies ajenas.

### Método y criterios siguientes

1. CI verde primero. Después, referencia de tres versiones en mismo runner y dependencias equivalentes cuando proceda; medir 20 intentos por celda intercalados y publicar CSV, mediana/p95/IQR, tasa de éxito, RAM y CPU. Para cada variante usar mismo vídeo y perfil, medir inicio real A/V y fallos; tiempos de extracción y primer byte son métricas distintas.
2. Experimentar con una variable por commit de prueba, registrar antes/después en el commit de aceptación o reversión solo cuando CI produzca evidencia. No aceptar cambios por una única muestra ni eliminar funcionalidades.
3. XP físico: probar portable candidato de CI en VM XP SP3 x86 y Atom N270/512 MB; clips 144/240/360, búsqueda directa y puente, cancelar/reintentar/cerrar, memoria de todo el árbol, paginación, sonido audible, cuadro visible y 20 repeticiones por condición. Windows 10/11 reales también pendientes. No usar un EXE candidato como release definitivo.
4. No abrir PR hasta CI verde, revisión PE/imports y resultados revisados. No se ha medido el beneficio de las optimizaciones 0.6.0.

## Validación del 30/11/2026

El [registro de CI de corrección](https://github.com/kbdfh98uv/TubeLiviano/actions/runs/46170661356/job/141058117467) confirma compilación x86, 412 controles del reproductor y 110 comprobaciones GUI sin fallos. La comparación A/B no se ejecutó porque Git no estaba en PATH de MSYS2 (exit 127). El commit 1587bfe trasladó la creación del worktree a PowerShell, pero su nueva ejecución todavía no está verificada aquí. El PR #2 fue integrado; esto no demuestra una release validada.

La rama de validación incorpora diagnóstico HTTP del extractor empaquetado, conteos por modalidad y mediciones de primer byte, sin almacenar URLs de medios, valores de cabeceras o credenciales. Los resultados no equivalen a reproducción decodificada ni demuestran la causa del 403. La prueba en CI utiliza un video público y se detiene ante denegación o límites; no usa credenciales ni cambia controles de acceso. La construcción del portable reemplaza el directorio del motor moderno en lugar de superponer archivos antiguos. El ZIP sigue marcado como experimental y el workflow conserva evidencia aunque falle la prueba HTTP.

Criterios de cierre: resultados CI completos, comparación A/B reproducible con 20 muestras, reproducción real con imagen/audio, auditoría de dependencias/importaciones y prueba XP SP3/Atom. No publicar release estable ni atribuir una mejora de latencia hasta tener evidencia. La compatibilidad XP/Atom física sigue sin verificarse.


## Continuación 30/11/2026: comparación completada y diagnóstico vivo

La [CI A/B 46170903051](https://github.com/kbdfh98uv/TubeLiviano/actions/runs/46170903051) terminó correctamente: 412 comprobaciones sintéticas de controlador y 110 GUI sin fallos; 20/20 ensayos por versión/perfil. Datos del log del job compare (mediana / p95, ms), mismo entorno y audio dummy:

| Métrica | 0.5.5 | 0.6.0 |
| --- | ---: | ---: |
| Primer color 144p | 579,5 / 652 | 569 / 618 |
| Primer color 240p | 569 / 617 | 601 / 616 |
| Primer color 360p | 480 / 623 | 485,5 / 621 |
| Primer A/V estadístico 240p | 406 / 407 | 406 / 407 |
| Extractor --version | 460,5 / 464 | 460,5 / 496 |
| RSS pico clip 240p (bytes) | 37701632 / 37916672 | 37734400 / 37863424 |

No se observa una mejora general de latencia offline; a 240p la mediana de primer color aumenta 32 ms. No confundir `--version` con resolver un vídeo ni extrapolar al Atom.

La [CI 46522293485](https://github.com/kbdfh98uv/TubeLiviano/actions/runs/46522293485) subió un ZIP candidato de 54.655.612 bytes, pero el test HTTP emitió advertencia: 0/3 extracciones. La [CI 46522353778](https://github.com/kbdfh98uv/TubeLiviano/actions/runs/46522353778) volvió a superar 412 + 110 controles y empaquetó el candidato; la comprobación HTTP estricta falló (0/3, 1328/1078/1063 ms). El fallo de red no está resuelto y el verde del run anterior NO acredita acceso a YouTube.

El commit [b9fa26d](https://github.com/kbdfh98uv/TubeLiviano/commit/b9fa26d4aaa79740ff05e2c3ed2293d92a73980d) añade clasificación limitada de errores sin copiar stderr, pruebas offline de categorías, escritura atómica del informe y parada inmediata ante denegación del medio. Su CI debe verificarse antes de atribuirle resultados. No modifica VLC ni el frontend. Si el runner exige autenticación o deniega el acceso, conservar la evidencia y probar en la red del usuario de forma autorizada; no modificar controles de acceso.

El ZIP candidato se descarga desde Artifacts de los runs, no como release definitiva. La prueba CLI de diagnóstico usa Python en un host moderno y se encuentra en `source/scripts/diagnose-http.py` dentro del portable. Consultar `--help` y `--self-test`; no requiere modificar la instalación del Atom ni implica que el frontend reproduzca vídeo en línea.


### Continuación: política de errores y tamaño del ejecutable

- [CI 46522812585](https://github.com/kbdfh98uv/TubeLiviano/actions/runs/46522812585): el diagnóstico aún devolvió `unknown_extract_error` 3/3; no se conoce la causa del fallo. [CI 46521811252](https://github.com/kbdfh98uv/TubeLiviano/actions/runs/46521811252): una prueba A/B falló en la propia referencia 0.5.5 (144p, vídeo decodificado pero sin cuadros presentados), sin atribución causal a 0.6.0. Se conserva el criterio estricto y toda la evidencia.
- [CI 46522965950](https://github.com/kbdfh98uv/TubeLiviano/actions/runs/46522965950): PE32, importaciones y recursos básicos aprobados; el binario de 102.912 bytes no cumple el límite estricto de 100 KiB. No se publicó un candidato de ese run. El límite se mantiene.
- [0dd8ab8](https://github.com/kbdfh98uv/TubeLiviano/commit/0dd8ab896a611bca52c8a3764fe76d12d0a04e2a): el frontend omite la segunda extracción de formatos ante denegaciones explícitas 403/429, autenticación o contenido no disponible. Los fallos genéricos conservan la política de fallback. No hay medición todavía de la latencia evitada ni prueba de que resuelva YouTube.
- [91ffefc](https://github.com/kbdfh98uv/TubeLiviano/commit/91ffefc199d82130095a1e7cd9b691ab83f4f702): preflight local de ejecutables y flags; A/B con motor moderno limpio e idéntico; comparación aislada de cinco configuraciones de compilador sin adoptar flags no medidos.
- CI ejecuta ahora las regresiones del motor directo/persistente y conserva el diagnóstico HTTP incluso si falla la auditoría de tamaño. No se relaja ninguna puerta de publicación. Resultados nuevos pendientes de verificación.


### Continuación: puente y optimización de espacio

- [Experimentos de compilación 46523857536](https://github.com/kbdfh98uv/TubeLiviano/actions/runs/46523857536): 103.424 bytes con flags actuales; 103.936 con `-fno-inline-small-functions`; 103.424 con los otros tres flags. Se descartan estos cambios. El [portable de ese commit](https://github.com/kbdfh98uv/TubeLiviano/actions/runs/46523857461) falla el límite de 100 KiB y las tres extracciones siguen devolviendo error desconocido.
- [5cab56b](https://github.com/kbdfh98uv/TubeLiviano/commit/5cab56b73216a5da3dcb663c49b76e1736b44f35): el puente conserva cabeceras ordinarias por entrada, excluye credenciales, limita el TTL desde el inicio de resolución y evita doble limpieza concurrente. [CI del puente](https://github.com/kbdfh98uv/TubeLiviano/actions/runs/46524762980): 11/11 pruebas, incluidos H.264/AAC a 24 fps con FFmpeg local, desconexión y caché.
- [4ec0601](https://github.com/kbdfh98uv/TubeLiviano/commit/4ec06015f1f232f86cab48f5a30eb30a9cece44e): se acortaron mensajes repetitivos y las constantes ASCII de clasificación; no se eliminaron funciones ni se cambió el límite. El ahorro de cadenas no equivale a tamaño PE medido. Nueva compilación y regresiones pendientes.
- La siguiente revisión del puente invalida la caché si FFmpeg termina anormalmente y no reintenta una denegación explícita del medio. Se añade cobertura de ambos casos y se registra únicamente tamaño de stdout/stderr y código de salida del diagnóstico, nunca contenido de stderr. No hay verificación de acceso YouTube ni release final.


### Auditoría de tamaño superada

[CI 46525004412](https://github.com/kbdfh98uv/TubeLiviano/actions/runs/46525004412): 412+110 pruebas, 4 auditorías del candidato y 2 comprobaciones de versión aprobadas; ZIP candidato subido (54.661.607 bytes). [Experimentos 46525004390](https://github.com/kbdfh98uv/TubeLiviano/actions/runs/46525004390): frontend **101.376 bytes (99 KiB)** frente a 103.424, sin relajar el presupuesto; los flags adicionales no mejoran el resultado. La prueba HTTP sigue fallando 0/3, por tanto no es release. [CI 46523857536](https://github.com/kbdfh98uv/TubeLiviano/actions/runs/46523857536) aprobó 119 controles del extractor directo y 104 del persistente. [CI 46525175364](https://github.com/kbdfh98uv/TubeLiviano/actions/runs/46525175364) aprobó 13 pruebas del puente.

Se incorpora Diagnostico.cmd y eventos nativos adicionales para separar extracción, caché y reproducción en la máquina real. Pendiente validar su empaquetado y comprobar que no supera el límite del frontend.


### Fallo identificado del vídeo de prueba y nueva referencia

[CI 46525755780](https://github.com/kbdfh98uv/TubeLiviano/actions/runs/46525755780) registró `content_unavailable`, código de salida 1, 56 bytes stderr, JSON null y ningún código HTTP explícito. El extractor indicó contenido no disponible para BaW_jenozKc; no es evidencia de un fallo HTTP 403 ni de una latencia general del extractor. Se sustituye exclusivamente el vídeo de prueba por Big Buck Bunny, Blender Foundation, CC BY, publicado por Blender: https://www.youtube.com/watch?v=YE7VzlLtp-4. No se cambia autenticación, cliente YouTube, TLS, ni se rebaja la puerta de validación; se detiene ante una denegación. Se amplía la clasificación nativa del mismo mensaje. El ZIP del CI anterior sí incluye Diagnostico.cmd y pasó la auditoría; aún no es release. Se añade una prueba real de decodificación local en el candidato Windows con evidencia por perfil 144/240/360p, audio dummy, no hardware XP.


### Perfil de red y comparación A/B adicional

[CI 46525175364](https://github.com/kbdfh98uv/TubeLiviano/actions/runs/46525175364): 20/20 por versión y perfil, Windows Server 2022, 16 GiB, clips locales, audio dummy. Primera imagen visible (mediana/p95 en ms): 144p 392/554 frente a 391,5/432; 240p 395/570 frente a 392,5/404; 360p 370,5/405 frente a 369/402. Primera imagen y audio según estadísticas a 240p: 312,5/313 frente a 312/313. No se extrapola a YouTube ni a Atom. El perfilador Python del host ahora clasifica peticiones por finalidad, mide intervalos DNS/conexión/TLS hasta cabeceras cuando el backend permite observarlos, conserva códigos HTTP y Content-Length declarado, sin confundirlos con el tamaño real de cuerpo. Solo prueba un byte de medio, sin credenciales ni redirecciones, se detiene al recibir 403/429. No mide el ejecutable empaquetado; no sustituye Diagnostico.cmd. Prueba offline del perfilador incorporada a CI.


### Validación offline del portable y bloqueo remoto confirmado

[CI 46526877756](https://github.com/kbdfh98uv/TubeLiviano/actions/runs/46526877756) aprobó auditoría PE, versión y decodificación local de los tres perfiles en el candidato exacto: 144p 170 cuadros presentados/345 buffers de audio; 240p 177/345; 360p 177/345. Audio dummy, Windows Server 2022. Artefacto 15428274211. El nuevo vídeo devolvió `authentication_required` en 1.750 ms, sin código HTTP explícito, y la prueba terminó tras un único intento. No se intentó sortear autenticación ni se acredita fallo en el equipo del usuario. La puerta online sigue siendo estricta; pasa a un job separado que descarga y verifica el SHA256 del mismo artefacto auditado. La compilación/offline puede aprobar de forma independiente, pero el workflow completo seguirá fallando si no hay evidencia HTTP. No hay release final.
