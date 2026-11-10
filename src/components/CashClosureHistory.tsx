import { useState } from "react";
import { closuresApi, type ClosureEvent } from "../api/cashClosures";
import { formatMoney } from "../utils/money";
import { amountKeys } from "../utils/cashClosure";

const labels = { cash: "Efectivo", transfers: "Transferencias", posnet: "Posnet", orders: "Pedidos" };
const kinds = { confirmed: "Confirmación", reopened: "Reapertura", legacy: "Estado legado" };

export function CashClosureHistory({ date }: { date: string }) {
  const [events, setEvents] = useState<ClosureEvent[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [more, setMore] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const load = async () => {
    setBusy(true); setError("");
    try {
      const rows = await closuresApi.history(date, events.at(-1)?.revision ?? 0);
      setEvents(previous => [...previous, ...rows]); setMore(rows.length === 100); setLoaded(true);
    } catch (reason) { setError(reason instanceof Error ? reason.message : "No se pudo cargar el historial"); }
    finally { setBusy(false); }
  };
  return <section className="data-card">
    <h2>Historial de cierres</h2>
    <p>Las confirmaciones anteriores se conservan aunque el cierre se reabra.</p>
    {error && <p role="alert">{error}</p>}
    {events.map(event => <details key={event.id}>
      <summary>{kinds[event.kind]} · revisión {event.revision} · {new Date(event.occurred_at).toLocaleString("es-AR", { timeZone: "America/Argentina/Buenos_Aires" })}</summary>
      <p>Actor: {event.actor_id ?? "Desconocido (legado)"}</p>
      {event.kind === "legacy" && <p>Estado encontrado al migrar. Esta fecha no es la fecha de confirmación. No se recuperaron confirmaciones anteriores.</p>}
      {event.kind === "reopened" && <p>Reapertura a borrador. Estos totales son los conservados de la confirmación previa; no una nueva conciliación.</p>}
      {event.snapshot.confirmed_at && <p>Confirmado: {new Date(event.snapshot.confirmed_at).toLocaleString("es-AR", { timeZone: "America/Argentina/Buenos_Aires" })}</p>}
      <dl>{amountKeys.map(key => <div key={key}><dt>{labels[key]}</dt><dd>{event.snapshot.amounts[key].map(formatMoney).join(" + ")}</dd></div>)}</dl>
      <p>Total de caja: {formatMoney(event.snapshot.total)} · Sistema: {formatMoney(event.snapshot.sales_total)} · Diferencia: {formatMoney(event.snapshot.difference)}</p>
    </details>)}
    {loaded && !events.length && <p>No hay eventos registrados para esta fecha.</p>}
    {(!loaded || more || error) && <button className="button secondary" disabled={busy} onClick={() => void load()}>{busy ? "Cargando…" : loaded ? "Cargar más" : "Consultar historial"}</button>}
  </section>;
}
