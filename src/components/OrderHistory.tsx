import { useEffect, useState } from "react";
import { ordersApi } from "../api/orders";
import type { Order, OrderEvent } from "../types/order";
import { Modal } from "./Modal";
import { formatOrderDate, formatOrderInstant } from "../utils/orders";

const actions: Record<string, string> = { created: "Creación", edited: "Edición", received: "Recepción", delivery_reverted: "Recepción revertida", paid: "Pago completo registrado", cancelled: "Anulación", legacy: "Estado inicial legado", calendar_advanced: "Actualización del calendario" };
const fields: Record<string, string> = { supplier: "Proveedor", total: "Total", order_date: "Fecha del pedido", original_expected_date: "Llegada original", expected_date: "Llegada prevista", arrived_date: "Llegada real", delivered: "Recibido", payment_status: "Estado del pago", payment_method: "Medio de pago", cash_amount: "Efectivo", mp_amount: "Mercado Pago", billing: "Facturación", notes: "Notas", revision: "Revisión", reschedule_count: "Reprogramaciones", missed_closures: "Cierres vencidos", cancelled_at: "Fecha de anulación" };
const display = (value: unknown): string => {
  if (value == null || value === "") return "—";
  if (typeof value === "boolean") return value ? "Sí" : "No";
  if (Array.isArray(value)) return value.map(display).join(", ") || "—";
  // Fechas de negocio e instantes de auditoría se muestran como dd/mm/aaaa con el día.
  if (typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value)) return formatOrderDate(value);
  if (typeof value === "string" && /^\d{4}-\d{2}-\d{2}T/.test(value)) return formatOrderInstant(value);
  return ({ paid: "Pagado", debt: "Deuda", cash: "Efectivo", mp: "Mercado Pago", mixed: "Mixto", white: "Con factura", black: "Sin factura" } as Record<string, string>)[String(value)] ?? String(value);
};

export function OrderHistory({ order, onClose }: { order: Order; onClose: () => void }) {
  const [events, setEvents] = useState<OrderEvent[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(true);
  const [more, setMore] = useState(false);
  useEffect(() => {
    let active = true;
    ordersApi.history(order.id).then(rows => { if (active) { setEvents(rows); setMore(rows.length === 100); } })
      .catch(reason => { if (active) setError(reason instanceof Error ? reason.message : "No se pudo cargar el historial"); })
      .finally(() => { if (active) setBusy(false); });
    return () => { active = false; };
  }, [order.id]);
  const next = async () => {
    setBusy(true); setError("");
    try {
      const rows = await ordersApi.history(order.id, events.at(-1)?.sequence ?? 0);
      setEvents(previous => [...previous, ...rows]); setMore(rows.length === 100);
    } catch (reason) { setError(reason instanceof Error ? reason.message : "No se pudo cargar el historial"); }
    finally { setBusy(false); }
  };
  return <Modal titleId="order-history-title" isBusy={busy} onClose={onClose}>
    <div className="modal-header"><h2 id="order-history-title">Historial · {order.supplier}</h2><button disabled={busy} onClick={onClose} aria-label="Cerrar">×</button></div>
    <p>Registros conservados de cada operación. Los informes de compras muestran el estado actual, no una foto histórica.</p>
    {error && <p role="alert">{error}</p>}
    {events.map(entry => <article key={entry.id} className="orders-panel">
      <h3>{entry.changes.map(kind => actions[kind] ?? kind).join(" · ")}</h3>
      <p>{formatOrderInstant(entry.occurred_at)} · {entry.actor_id ?? "Actor desconocido (legado)"}</p>
      {entry.kind === "legacy" && <p>Estado observado al migrar. No demuestra cuándo se creó, recibió o pagó este pedido.</p>}
      {entry.kind === "paid" && <p>Pago completo: {display(entry.after.total)} · Efectivo {display(entry.after.cash_amount)} · Mercado Pago {display(entry.after.mp_amount)}</p>}
      <dl>{Object.entries(fields).filter(([key]) => !entry.before || JSON.stringify(entry.before[key]) !== JSON.stringify(entry.after[key])).map(([key, label]) => <div key={key}><dt>{label}</dt><dd>{entry.before ? `${display(entry.before[key])} → ` : ""}{display(entry.after[key])}</dd></div>)}</dl>
    </article>)}
    {busy && <p role="status">Cargando…</p>}
    {(more || error) && <button disabled={busy} onClick={() => void next()}>Cargar más registros</button>}
  </Modal>;
}
