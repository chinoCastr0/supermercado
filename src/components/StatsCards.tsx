/**
 * Indicadores del conjunto filtrado completo (búsqueda + estado), calculados
 * por el servidor con una agregación SQL; no dependen de la página visible.
 */
import { Icon } from "./Icon";
import type { ProductSummary } from "../types/product";

export function StatsCards({ summary }: { summary: ProductSummary }) {
  return (
    <div className="stats-grid">
      <article className="stat-card">
        <div className="stat-icon violet"><Icon name="box" /></div>
        <div>
          <span>Productos en esta vista</span>
          <strong>{summary.total.toLocaleString("es-AR")}</strong>
          <small>según búsqueda y filtros</small>
        </div>
      </article>
      <article className="stat-card">
        <div className="stat-icon amber"><Icon name="alert" /></div>
        <div>
          <span>Carteles pendientes</span>
          <strong>{summary.pending.toLocaleString("es-AR")}</strong>
          <small>requieren impresión</small>
        </div>
      </article>
    </div>
  );
}
