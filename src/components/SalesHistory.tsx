/** Lista diaria paginada con detalles históricos expandibles; el total es del día completo. */
import { useState } from "react";
import { SALES_PAGE_SIZE, useSalesHistory } from "../hooks/useSalesHistory";
import { Pager } from "./Pager";
import { formatMoney } from "../utils/money";
import { Skeleton } from "./Skeleton";
import { NoticeBanner } from "./NoticeBanner";
export function SalesHistory({ date }: { date: string }) {
  // El padre remonta este componente con key={date}: cada fecha empieza en la página 1.
  const [page, setPage] = useState(1);
  const { data, error, loading, refresh } = useSalesHistory(date, page);
  if (loading) return <Skeleton label="Cargando ventas" />;
  if (error) return <><NoticeBanner notice={{ kind: "error", message: error }} onClose={refresh} /><button className="button secondary" onClick={refresh}>Reintentar</button></>;
  return <div className="cash-history">
    <div className="page-heading"><h2>Total del día: {formatMoney(data?.total ?? "0.00")} · {data?.count ?? 0} ventas</h2><button className="button secondary" onClick={refresh}>Actualizar</button></div>
    {!data?.sales.length && <div className="state-panel"><h3>Sin ventas registradas</h3><p>No hay ventas para esta fecha.</p></div>}
    {data?.sales.map((sale) => <details className="data-card cash-sale" key={sale.id}>
      <summary>Venta #{sale.id} · {new Date(sale.created_at).toLocaleTimeString("es-AR", { timeZone: "America/Argentina/Buenos_Aires", hour: "2-digit", minute: "2-digit" })} · {sale.items.reduce((count, item) => count + item.quantity, 0)} artículos ? {formatMoney(sale.total)}{sale.name && <small>Nombre: {sale.name}</small>}<small>Cajero: {sale.cashier}</small></summary>
      {sale.items.map((item, index) => <div className="cash-sale-item" key={index}><span>{item.name}<small>{item.barcode || "Producto manual"} · {item.quantity} · {formatMoney(item.price)}</small></span><strong>{formatMoney(item.subtotal)}</strong></div>)}
      <p>Pago: {formatMoney(sale.paid)} · Vuelto: {formatMoney(sale.change)}</p>
    </details>)}
    {data && data.count > SALES_PAGE_SIZE && <Pager page={page} pageSize={SALES_PAGE_SIZE} total={data.count} shown={data.sales.length} onPageChange={setPage} />}
  </div>;
}
