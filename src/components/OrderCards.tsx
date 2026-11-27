import type { Order } from "../types/order";
import { formatMoney } from "../utils/money";
import { formatOrderDate, formatOrderInstant, paymentLabels } from "../utils/orders";

export function OrderCards({ orders, actions }: { orders: Order[]; actions?: (order: Order) => React.ReactNode }) {
  if (!orders.length) return <p className="orders-empty">No hay pedidos en este período.</p>;
  return <div className="orders-cards">{orders.map(order => <article className={`order-card ${order.delivered ? "arrived" : "pending"}`} key={order.id}>
    {order.cancelled_at && <p><strong>Anulado</strong> · {formatOrderInstant(order.cancelled_at)}</p>}
    <div className="orders-toolbar"><strong>{order.supplier}</strong><strong>{formatMoney(order.total)}</strong></div>
    <div className="orders-status"><span>{order.delivered ? "Llegó" : "Pendiente"}</span><span className={order.payment_status === "debt" ? "order-debt" : ""}>{order.payment_status === "debt" ? "Con deuda" : "Pagado"}</span></div>
    <p>Llegada prevista: {formatOrderDate(order.expected_date)} · {paymentLabels[order.payment_method]}</p>
    <p>Efectivo: {formatMoney(order.cash_amount)} · MP: {formatMoney(order.mp_amount)}</p>
    <details><summary>Datos del pedido</summary><dl>
      <dt>Fecha del pedido</dt><dd>{formatOrderDate(order.order_date)}</dd>
      <dt>Llegada original</dt><dd>{formatOrderDate(order.original_expected_date)}</dd>
      <dt>Llegada real</dt><dd>{order.arrived_date ? formatOrderDate(order.arrived_date) : "Sin registrar"}</dd>
      <dt>Reprogramaciones</dt><dd>{order.reschedule_count}</dd>
      <dt>Facturación</dt><dd>{order.billing === "white" ? "Blanco (con factura)" : "Negro (sin factura)"}</dd>
      <dt>Notas</dt><dd>{order.notes || "Sin notas"}</dd>
    </dl></details>
    {actions && <div className="orders-toolbar">{actions(order)}</div>}
  </article>)}</div>;
}
