# SQL histórico, no ejecutar como mecanismo de actualización

Estos archivos se conservan como antecedentes y fixtures de instalaciones
anteriores. Desde el 05/11/2026 la única ruta soportada es Alembic mediante
`python -m scripts.migrate_database check|upgrade`, desde `backend`.

Las revisiones congeladas viven en `alembic/versions` y sus recursos en
`schema_migrations`. No ejecutar estos SQL con psql ni combinarlos con el runner.
Ver [procedimiento de backup, adopción y recuperación](../../docs/MIGRACIONES.md).
