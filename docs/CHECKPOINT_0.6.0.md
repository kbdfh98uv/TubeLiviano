# TubeLiviano 0.6.0 — desarrollo experimental

Base: [0.5.5 7a3551e](https://github.com/kbdfh98uv/TubeLiviano/commit/7a3551eeea3d3bb136f82da109e603d9203ca327). [CI 0.5.5 aprobada](https://github.com/kbdfh98uv/TubeLiviano/actions/runs/46169373074): 412 checks sintéticos sin fallo, 20/20 clips por perfil, extractor moderno 1532,5→471,5 ms frente a 0.5.4. Windows Server 2022, no XP ni YouTube real.

## Cambios

- Búsqueda directa repetida: reutiliza resultados visibles exactos durante 60 s, mismo límite, sin segundo proceso ni conexión. Reintentar omite la caché.
- Work: unión de resultados y URLs, evita reservar ambos buffers simultáneamente (aprox. 18,8 KiB por petición; 32 KiB se mantienen para las URLs).
- Revisión de RAM disponible después de extraer, antes de retener el proceso.
- Puente: cuatro búsquedas y dos resoluciones recientes en RAM, TTL 60 s no renovable. Una resolución solo se guarda al emitir primer bloque; no prueba A/V decodificado. Falla temprana de caché: un intento fresco. Reintentar fuerza consulta nueva.
- CI compara 0.5.5 recompilada con 0.6.0, mismo motor y clips; pruebas sintéticas de búsqueda, caché y Puente con FFmpeg local. No se cambia XP, perfiles, búfer ni TLS.

Pendiente: CI, auditoría de importaciones, pruebas XP SP3/Atom N270 512 MB, red real y reproducción YouTube. No hay nuevo EXE o ZIP publicado; no atribuir mejoras cuantitativas a esta rama hasta contar con mediciones.
