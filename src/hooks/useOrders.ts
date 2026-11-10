import { useEffect, useRef, useState } from "react";
import { ordersApi } from "../api/orders";
import { HttpError } from "../api/http";
import type { Order, OrderReport, OrderSummary, OrderWrite } from "../types/order";
import { monthDays } from "../utils/orders";
import { revisionConflict, type RevisionConflict } from "../utils/conflicts";

/** Resultado de guardar: un conflicto trae el pedido vigente para compararlo con el borrador. */
export type OrderSaveResult = { ok: true } | { ok: false; conflict: RevisionConflict<Order> | null; rejected?: boolean; deleted?: boolean };
export type OrderBase = { id: number; revision: number };

const STALE_ACTION = "Otro usuario modificó este pedido. No se aplicó tu acción; la lista se actualizó para que lo revises y lo intentes de nuevo.";

/**
 * Lecturas acotadas: pedidos del mes visible (ventana del calendario), panel
 * agregado en SQL, proveedores e informe. Anulados y detalle del período se
 * paginan aparte; nunca se descarga el historial completo.
 */
export function useOrders(period: "week" | "month", date: string, reports: boolean) {
  const [data, setData] = useState<{ orders: Order[]; summary: OrderSummary; suppliers: string[]; report: OrderReport | null; key: string } | null>(null);
  const [revision, setRevision] = useState(0);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);
  const key = `${period}:${date}:${reports}:${revision}`;
  useEffect(() => {
    let active = true;
    const days = monthDays(date);
    Promise.all([ordersApi.list(days[0], days[days.length - 1]), ordersApi.summary(), ordersApi.suppliers(), reports ? ordersApi.report(period, date) : Promise.resolve(null)])
      .then(([orders, summary, suppliers, report]) => { if (active) { setData({ orders, summary, suppliers, report, key }); setError(""); } })
      .catch(reason => { if (active) setError(reason instanceof Error ? reason.message : "No se pudieron cargar los pedidos"); });
    return () => { active = false; };
  }, [period, date, reports, key]);
  const refresh = () => setRevision(r => r + 1);
  const run = async (action: () => Promise<unknown>, staleMessage?: string): Promise<OrderSaveResult> => {
    if (lock.current) return { ok: false, conflict: null };
    lock.current = true; setBusy(true); setError("");
    try { await action(); refresh(); return { ok: true }; }
    catch (reason) {
      const conflict = revisionConflict<Order>(reason);
      // Se recarga la lista de fondo, nunca el borrador abierto en el formulario.
      if (conflict) { setError(staleMessage ?? conflict.message); refresh(); return { ok: false, conflict }; }
      setError(reason instanceof Error ? reason.message : "No se pudo guardar el pedido");
      if (reason instanceof HttpError && reason.status === 404) refresh(); // Eliminado por otro usuario.
      const detail = reason instanceof HttpError ? (reason.body as { detail?: { code?: string } } | null)?.detail : null;
      return { ok: false, conflict: null,
        rejected: reason instanceof HttpError && [400, 401, 403, 422].includes(reason.status),
        deleted: reason instanceof HttpError && reason.status === 409 && detail?.code === "order_deleted" };
    }
    finally { lock.current = false; setBusy(false); }
  };
  return {
    orders: data?.orders ?? [], suppliers: data?.suppliers ?? [], report: data?.key === key ? data.report : null,
    summary: data?.summary ?? null, revision,
    loading: data?.key !== key && !error, busy, error, refresh,
    save: (payload: OrderWrite, base?: OrderBase, clientId?: string) =>
      run(() => {
        if (base) return ordersApi.update(base.id, payload, base.revision);
        if (!clientId) throw new Error("Falta el identificador del intento de creación.");
        return ordersApi.create(payload, clientId);
      }),
    deliver: async (order: Order, delivered: boolean) =>
      (await run(() => ordersApi.delivery(order.id, delivered, order.revision), STALE_ACTION)).ok,
    remove: async (order: Order) =>
      (await run(() => ordersApi.remove(order.id, order.revision), STALE_ACTION)).ok,
    pay: async (order: Order) =>
      (await run(() => ordersApi.pay(order.id, order.revision), STALE_ACTION)).ok,
  };
}
