# monitor_noticias

**Project**

`monitor_noticias` — Flujo automatizado para recolectar, procesar y generar reportes de noticias.

**Descripción**

- **Propósito:** Recolectar noticias diariamente, aplicar pre-procesado y uso de COPILOT(ANTES LLM) para resúmenes, y generar reportes semanales.
- **Salida principal:** Artefactos y resúmenes en el directorio `files/`. Backups en el remoto `azureblob:noticias` gestionado con `rclone`.

**Archivos y flujos principales**

- `diario.sh` — Flujo diario: ejecuta `obtener_noticias.py`, `procesar_url.py` y sube respaldos con `rclone`.
- `semanal.sh` — Flujo semanal: descarga datos recientes, ejecuta `procesar_llm.py` y `procesar_reporte_final.py`, y sube resultados.
- `DOCUMENTACION_PROCESOS.md` — Documento con detalle operativo (pasos, variables, dependencias y ejemplos de `cron`).

**Dependencias**

- `python3` (ejecutar scripts Python del repo).
- `rclone` con configuración en `~/.config/rclone/rclone.conf`.
- `/opt/lib_anasac/anasac/cli_anasac.py` (opcional, usado en `semanal.sh` para obtener config de `rclone`).
- (Opcional) `docker`/`ollama` para ejecutar modelos LLM localmente si se decide usar esa opción.

**Variables / remotos**

- `conn_name`: nombre del remoto (ej. `azureblob`).
- `drive_id`: identificador del drive/SharePoint (ej. `cadmo333`).
- Remoto de rclone usado en los scripts: `azureblob:noticias`.
- Directorio de trabajo local: `files/`.

**Ejecución rápida**

- Ejecutar flujo diario:

	```bash
	./diario.sh
	```

- Ejecutar flujo semanal:

	```bash
	./semanal.sh
	```

**Despliegue sugerido (cron)**

- Cron diario a las 02:00:

	```cron
	0 2 * * * /bin/bash /path/to/monitor_noticias/diario.sh >> /path/to/monitor_noticias/logs/diario.log 2>&1
	```

- Cron semanal (lunes 03:00):

	```cron
	0 3 * * 1 /bin/bash /path/to/monitor_noticias/semanal.sh >> /path/to/monitor_noticias/logs/semanal.log 2>&1
	```

**Operación y mantenimiento**

- Verificar `rclone` antes de ejecutar los scripts; use `cli_anasac.py` si necesita regenerar `rclone.conf`.
- Asegurar permisos de lectura/escritura para `files/` y `~/.config/rclone`.
- Añadir logs rotativos y validaciones de éxito tras cada paso (comprobar códigos de salida).

**Publicación en Bitbucket**

- Este `README.md` está preparado para Bitbucket; incluya `DOCUMENTACION_PROCESOS.md` como referencia operativa.
- Mantenga las credenciales y archivos sensibles fuera del repo; use el gestor de secretos del entorno.

**Contacto / mantenimiento**

- Actualice `conn_name` y `drive_id` si cambia la configuración remota.
- Para regenerar la configuración de `rclone` desde SharePoint:

	```bash
	/opt/lib_anasac/anasac/cli_anasac.py sharepoint get_rclone_config $conn_name $drive_id > ~/.config/rclone/rclone.conf
	```

--

Archivo actualizado: preparado para subir a Bitbucket. Consulte `DOCUMENTACION_PROCESOS.md` para información operativa más detallada.