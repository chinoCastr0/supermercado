# Convenciones del repositorio

- Documentar el estado vigente; la historia de entregas vive en Git.
- README contiene instalación, configuración local e índice documental.
- ARQUITECTURA contiene capas, decisiones, límites y deuda pendiente.
- CATALOGO, PEDIDOS y caja contienen contratos de negocio por dominio.
- MIGRACIONES contiene el contrato y procedimiento de evolución del esquema.
- DEPLOY_BACKEND es el único runbook operativo del VPS.
- VALIDACION_DESPLIEGUE contiene comandos de prueba y límites de cobertura.
- No crear informes de sesión ni archivos de resultados históricos.
- Integrar una decisión nueva en su documento responsable.
- Comentarios y docstrings nuevos o modificados se escriben en español.
- Explicar motivos, invariantes y efectos; evitar narrar código evidente.
- Al reemplazar algo, borrar lo sustituido si no conserva consumidores.
- Verificar referencias antes de borrar; documentar excepciones vigentes.
- No versionar PDFs generados, reportes, backups ni archivos temporales.
- No alterar migraciones publicadas ni debilitar tests.
- Preservar aislamiento, dinero exacto, revisiones e idempotencia.
- Actualizar enlaces y ejecutar los gates correspondientes a cada cambio.
