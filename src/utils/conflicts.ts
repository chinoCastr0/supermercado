/**
 * Conflictos de revisión (409 `revision_conflict`) de pedidos y cierres.
 * Funciones puras: detectan el conflicto y comparan el borrador local con el
 * estado vigente del servidor para que el usuario decida; nunca fusionan.
 */
import { formatMoney, normalizeMoneyInput, sumMoney } from "./money.ts";
import { amountKeys, type AmountKey, type Amounts } from "./cashClosure.ts";
import type { Order, OrderWrite } from "../types/order";

export type RevisionConflict<T> = { message: string; currentRevision: number | null; current: T | null };

/** Devuelve el conflicto si el error es un 409 de revisión; si no, null. */
export function revisionConflict<T>(error: unknown): RevisionConflict<T> | null {
  if (!error || typeof error !== "object" || !("status" in error) || error.status !== 409) return null;
  const body = "body" in error ? error.body : null;
  const detail = body && typeof body === "object" && "detail" in body ? body.detail : null;
  if (!detail || typeof detail !== "object" || !("code" in detail) || detail.code !== "revision_conflict") return null;
  const value = detail as { message?: unknown; current_revision?: unknown; current?: unknown };
  return {
    message: typeof value.message === "string" ? value.message : "Otro usuario modificó estos datos.",
    currentRevision: typeof value.current_revision === "number" ? value.current_revision : null,
    current: (value.current ?? null) as T | null,
  };
}

/** Borrador editable a partir de un pedido guardado. */
export function orderDraft(order: Order): OrderWrite {
  return {
    supplier: order.supplier, total: order.total, order_date: order.order_date, expected_date: order.expected_date,
    delivered: order.delivered, payment_status: order.payment_status, payment_method: order.payment_method,
    cash_amount: order.cash_amount, mp_amount: order.mp_amount, billing: order.billing, notes: order.notes,
  };
}

const orderLabels: Record<keyof OrderWrite, string> = {
  supplier: "Proveedor", total: "Monto total", order_date: "Fecha del pedido", expected_date: "Llegada prevista",
  delivered: "Entrega", payment_status: "Pago", payment_method: "Medio de pago", cash_amount: "Efectivo",
  mp_amount: "Mercado Pago", billing: "Facturación", notes: "Notas",
};
const moneyFields = new Set<keyof OrderWrite>(["total", "cash_amount", "mp_amount"]);
const words: Record<string, string> = {
  true: "Llegó", false: "No llegó", paid: "Pagado", debt: "Deuda", cash: "Efectivo", mp: "Mercado Pago",
  mixed: "Mixto", white: "Blanco", black: "Negro",
};

function orderValue(key: keyof OrderWrite, value: OrderWrite[keyof OrderWrite]): string {
  if (moneyFields.has(key)) {
    const normalized = normalizeMoneyInput(String(value));
    return normalized ? formatMoney(normalized) : String(value);
  }
  if (key === "supplier" || key === "notes") return String(value).trim();
  return words[String(value)] ?? String(value);
}

/** Campos en los que el borrador difiere del pedido actual, con valores legibles. */
export function orderConflictFields(draft: OrderWrite, current: Order) {
  const saved = orderDraft(current);
  return (Object.keys(orderLabels) as (keyof OrderWrite)[])
    .map((key) => ({ key, label: orderLabels[key], mine: orderValue(key, draft[key]), current: orderValue(key, saved[key]) }))
    .filter((field) => field.mine !== field.current);
}

const closureLabels: Record<AmountKey, string> = { cash: "Efectivo", transfers: "Transferencias", posnet: "Posnet", orders: "Pedidos" };

/** Subtotales por grupo del borrador y del cierre actual (importes ya normalizados). */
export function closureConflictRows(draft: Amounts, current: Amounts) {
  return amountKeys.map((key) => {
    const mine = sumMoney(draft[key]);
    const now = sumMoney(current[key]);
    return { key, label: closureLabels[key], mine, current: now, differs: mine !== now || draft[key].join() !== current[key].join() };
  });
}
