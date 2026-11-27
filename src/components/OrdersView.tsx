import { useState } from "react";
import { useOrders } from "../hooks/useOrders";
import { usePermissions } from "../hooks/usePermissions";
import { addDays, businessDay, businessToday, formatOrderDate, formatOrderMonth, isBusinessDay, monthDays, orderWeek, paymentLabels, shiftMonth } from "../utils/orders";
import { formatMoney } from "../utils/money";
import type { Order } from "../types/order";
import { OrderForm } from "./OrderForm";
import { OrderCards } from "./OrderCards";
import { OrderReports } from "./OrderReports";
import { OrderHistory } from "./OrderHistory";
import { PagedOrders } from "./PagedOrders";
import { ordersApi } from "../api/orders";

export function OrdersView({ storageKey }: { storageKey: string }) {
  const can = usePermissions();
  const [history, setHistory] = useState<Order | null>(null);
  const today = businessToday();
  const [tab, setTab] = useState<"calendar" | "week" | "month">("calendar");
  const [date, setDate] = useState(today);
  const [editor, setEditor] = useState<{ order: Order | null } | null>(() => {
    if (!can.isAdmin) return null;
    try { return sessionStorage.getItem(storageKey) ? { order: null } : null; }
    catch { return { order: null }; }
  });
  const state = useOrders(tab === "week" ? "week" : "month", date, can.isAdmin && tab !== "calendar");
  // Panel calculado por el servidor sobre todos los pedidos activos (SQL).
  const due = state.summary?.due ?? [];
  const days = monthDays(date);
  // La ventana del servidor ya trae sólo el mes visible, por llegada proyectada.
  const inMonth = state.orders;
  const overdue = state.summary?.overdue ?? { count: 0, cash: "0.00", mp: "0.00" };
  const actions = (order: Order) => <>
    {can.isAdmin && <button className="button secondary sm" onClick={() => setHistory(order)}>Historial</button>}
    {can.canDeliverOrders && !order.delivered && <button className="button secondary sm" disabled={state.busy || !isBusinessDay(today)} onClick={() => void state.deliver(order, true)}>Llegó</button>}
    {can.isAdmin && <><button className="button secondary sm" disabled={state.busy} onClick={() => setEditor({ order })}>Editar</button>{order.payment_status === "debt" && <>
      <button className="button primary sm" disabled={state.busy} onClick={() => { if (window.confirm(`¿Confirmás que realizaste el pago completo de ${formatMoney(order.total)} a ${order.supplier}? Efectivo: ${formatMoney(order.cash_amount)}; Mercado Pago: ${formatMoney(order.mp_amount)}. Se registrará ahora y no podrá revertirse desde esta aplicación.`)) void state.pay(order); }}>Registrar pago completo</button>
      <button className="button danger sm" disabled={state.busy} onClick={() => { if (window.confirm(`¿Anular el pedido de ${order.supplier} por ${formatMoney(order.total)}? Se conservará su historial.`)) void state.remove(order); }}>Anular</button>
    </>}</>}
  </>;
  const navigate = (offset: number) => setDate(tab === "week" ? addDays(orderWeek(date).start, offset * 7) : shiftMonth(date, offset));
  return <section className="content orders-view">
    <div className="page-heading"><div><h1>Pedidos</h1><p>Entregas, pagos y compras a proveedores. De lunes a sábado.</p></div><div className="heading-actions"><button className="button secondary" disabled={state.busy} onClick={state.refresh}>Actualizar</button>{can.isAdmin && <button className="button primary" onClick={() => setEditor({ order: null })}>Nuevo pedido</button>}</div></div>
    {state.error && <p role="alert" className="notice error">{state.error}</p>}
    {state.loading && <p role="status">Cargando pedidos…</p>}
    {!state.loading && due.length > 0 && <section className="orders-today"><h2>Hoy llegan {due.length} pedidos</h2>{due.map(o => <div className="orders-today-row" key={o.id}>
      <div><strong>{o.supplier} · {formatMoney(o.total)}</strong><p>{paymentLabels[o.payment_method]} · {o.payment_status === "paid" ? "Ya pagado" : `Preparar efectivo: ${formatMoney(o.cash_amount)} · MP: ${formatMoney(o.mp_amount)}`}</p></div>
      {can.canDeliverOrders && <div className="orders-toolbar"><button className="button primary" disabled={state.busy} onClick={() => void state.deliver(o, true)}>Llegó</button><button className="button secondary" disabled={state.busy} onClick={() => void state.deliver(o, false)}>No llegó</button></div>}
    </div>)}<p>“No llegó” lo mantiene pendiente. Al terminar el día pasa al siguiente día hábil.</p></section>}
    <section aria-label="Dinero a preparar"><h2>Plata a tener lista</h2><p>Sólo deudas, separadas por llegada prevista. {isBusinessDay(today) ? `Hoy: ${formatOrderDate(today)}.` : "Hoy domingo está cerrado; las entregas continúan el lunes."}</p>
      <div className="orders-ready">{(state.summary?.ready ?? []).map(day => <div className="data-card orders-panel" key={day.date}><strong>{day.date === today ? `Hoy · ${formatOrderDate(day.date)}` : formatOrderDate(day.date)}</strong><span>Efectivo {formatMoney(day.cash)}</span><span>MP {formatMoney(day.mp)}</span></div>)}</div>
      {overdue.count > 0 && <p className="notice warning">Deudas de entregas anteriores ({overdue.count}): efectivo {formatMoney(overdue.cash)} · MP {formatMoney(overdue.mp)}. Revisalas en el calendario.</p>}
    </section>
    <div className="orders-toolbar orders-navigation"><div className="orders-toolbar"><button className="button secondary" aria-pressed={tab === "calendar"} onClick={() => setTab("calendar")}>Calendario</button>{can.isAdmin && <><button className="button secondary" aria-pressed={tab === "week"} onClick={() => setTab("week")}>Informe semanal</button><button className="button secondary" aria-pressed={tab === "month"} onClick={() => setTab("month")}>Informe mensual</button></>}</div>
      <div className="orders-toolbar"><button className="button secondary" aria-label="Período anterior" onClick={() => navigate(-1)}>←</button><strong>{tab === "week" ? `${formatOrderDate(orderWeek(date).start)} al ${formatOrderDate(orderWeek(date).end)}` : formatOrderMonth(date)}</strong><button className="button secondary" aria-label="Período siguiente" onClick={() => navigate(1)}>→</button><button className="button secondary" onClick={() => setDate(today)}>Hoy</button></div>
    </div>
    {tab === "calendar" && <>
      <p>Pendiente · Llegó · Con deuda. Los domingos no tienen entregas.</p>
      <div className="orders-calendar">
        {["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"].map(d => <strong className="orders-day-heading" key={d}>{d}</strong>)}
        {Array.from({ length: (new Date(`${days[0]}T12:00:00Z`).getUTCDay() + 6) % 7 }, (_, i) => <div key={`blank-${i}`} />)}
        {days.map(day => <section className={`orders-day ${!isBusinessDay(day) ? "closed" : ""} ${day === today ? "today" : ""}`} key={day} aria-label={formatOrderDate(day)}>
          <strong>{day.slice(8)} {!isBusinessDay(day) && "Cerrado"}</strong>
          {isBusinessDay(day) && inMonth.filter(o => businessDay(o.expected_date) === day).map(o => <details className={`order-calendar-item ${o.delivered ? "arrived" : "pending"}`} key={o.id}><summary>{o.supplier}<br />{formatMoney(o.total)}<br /><small>{o.delivered ? "Llegó" : "Pendiente"}{o.payment_status === "debt" ? " · Con deuda" : " · Pagado"}</small></summary><OrderCards orders={[o]} actions={actions} /></details>)}
        </section>)}
      </div>
      <div className="orders-mobile-list"><OrderCards orders={[...inMonth].sort((a, b) => a.expected_date.localeCompare(b.expected_date))} actions={actions} /></div>
      {!inMonth.length && <p className="orders-empty">No hay entregas previstas para este mes.</p>}
    </>}
    {tab !== "calendar" && state.report && <OrderReports report={state.report} monthly={tab === "month"} />}
    {can.isAdmin && <details><summary>Pedidos anulados ({state.summary?.cancelled_count ?? 0})</summary><PagedOrders key={state.revision} load={page => ordersApi.cancelled(page)} actions={order => <button className="button secondary" onClick={() => setHistory(order)}>Historial</button>} /></details>}
    {history && <OrderHistory key={history.id} order={history} onClose={() => setHistory(null)} />}
    {editor && <OrderForm key={editor.order?.id ?? "new"} order={editor.order} storageKey={storageKey} suppliers={state.suppliers} busy={state.busy} error={state.error} onClose={() => setEditor(null)} onSave={state.save} />}
  </section>;
}
