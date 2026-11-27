import type { OrderReport } from "../types/order";
import { formatMoney, sumMoney } from "../utils/money";
import { formatOrderDate, percentage } from "../utils/orders";
import { PagedOrders } from "./PagedOrders";
import { ordersApi } from "../api/orders";

function Bars({ title, values }: { title: string; values: { name: string; total: string }[] }) {
  const total = sumMoney(values.map(v => v.total));
  return <section className="data-card orders-panel"><h3>{title}</h3>{values.length ? values.map((value, index) => {
    const percent = percentage(value.total, total);
    return <div className="order-bar" key={`${value.name}-${index}`}>
      <div><span>{value.name}</span><span>{formatMoney(value.total)} · {percent}%</span></div>
      <svg viewBox="0 0 100 5" preserveAspectRatio="none" role="img" aria-label={`${value.name}: ${percent}%`}><rect width="100" height="5" className="bar-track" /><rect width={percent} height="5" className="bar-value" /></svg>
    </div>;
  }) : <p>Sin movimientos.</p>}</section>;
}

export function OrderReports({ report, monthly }: { report: OrderReport; monthly: boolean }) {
  return <div className="orders-report">
    <p>Del {formatOrderDate(report.start)} al {formatOrderDate(report.end)}. Compras según fecha del pedido (domingo se imputa al lunes siguiente). Los estados de pago son actuales.</p>
    {monthly && <p>Las semanas que cruzan de mes incluyen sólo las compras del mes seleccionado.</p>}
    <div className="orders-totals">{[["Gastado / comprometido", report.total], ["Pagado", report.paid], ["Adeudado", report.debt]].map(([label, value]) => <div className="data-card orders-panel" key={label}><span>{label}</span><strong>{formatMoney(value)}</strong></div>)}</div>
    <div className="orders-charts">
      <Bars title="Efectivo vs Mercado Pago" values={[{ name: "Efectivo", total: report.cash }, { name: "Mercado Pago", total: report.mp }]} />
      <Bars title="Blanco vs negro" values={[{ name: "Blanco", total: report.white }, { name: "Negro", total: report.black }]} />
      <Bars title="Gasto por proveedor" values={report.suppliers} />
      {monthly && <Bars title="Comparación por semana (lunes a sábado)" values={report.weeks.map(w => ({ name: `${formatOrderDate(w.start)} al ${formatOrderDate(w.end)}`, total: w.total }))} />}
    </div>
    <div className="notice info"><p>Costos e ingresos: {report.income_note}</p></div>
    {report.missed.map(group => <section className="orders-missed" key={group.closing}>
      <h3>Pendientes al cierre del {formatOrderDate(group.closing)}</h3>
      <p>Se trasladaron al siguiente día hábil. La alerta se conserva aunque después hayan llegado; el contador muestra las reprogramaciones acumuladas hasta hoy.</p>
      <ul>{group.orders.map(order => <li key={order.id}>{order.supplier} · Original: {formatOrderDate(order.original_expected_date)} · {order.reschedule_count} reprogramaciones · {order.delivered ? "Ya llegó" : "Aún pendiente"}</li>)}</ul>
    </section>)}
    <h3>Todos los pedidos del período ({report.order_count})</h3>
    <PagedOrders key={`${report.start}:${report.end}`} load={page => ordersApi.period(report.start, report.end, page)} />
  </div>;
}
