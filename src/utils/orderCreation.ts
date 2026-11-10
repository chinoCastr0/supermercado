import type { OrderWrite } from "../types/order";

export type OrderAttempt = { clientId: string; draft: OrderWrite; submitted: boolean };
type Storage = Pick<globalThis.Storage, "getItem" | "setItem" | "removeItem">;

export function restoreOrderAttempt(storage: Storage, key: string): OrderAttempt | null {
  const raw = storage.getItem(key);
  if (!raw) return null;
  const value = JSON.parse(raw) as OrderAttempt;
  const draft = value?.draft;
  if (!value || !/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(value.clientId) ||
      typeof value.submitted !== "boolean" || !draft ||
      !["supplier", "total", "order_date", "expected_date", "cash_amount", "mp_amount", "notes"].every(k => typeof draft[k as keyof OrderWrite] === "string") ||
      typeof draft.delivered !== "boolean" || !["white", "black"].includes(draft.billing) ||
      !["paid", "debt"].includes(draft.payment_status) || !["cash", "mp", "mixed"].includes(draft.payment_method)) {
    throw new Error("No se pudo recuperar el borrador. Conservá los datos del navegador y revisá el pedido antes de crear otro.");
  }
  return value;
}

export function persistOrderAttempt(storage: Storage, key: string, attempt: OrderAttempt) {
  // Fallar antes de enviar si no se puede garantizar recuperación tras recarga.
  storage.setItem(key, JSON.stringify(attempt));
}

export async function submitOrderAttempt<T extends { ok: boolean; rejected?: boolean }>(
  storage: Storage, key: string, attempt: OrderAttempt,
  send: (draft: OrderWrite, clientId: string) => Promise<T>,
): Promise<{ result: T; attempt: OrderAttempt }> {
  const pending = { ...attempt, submitted: true };
  persistOrderAttempt(storage, key, pending);
  const result = await send(pending.draft, pending.clientId);
  if (result.ok) storage.removeItem(key);
  // Un rechazo posterior no descarta la incertidumbre de una llamada anterior.
  const next = !attempt.submitted && result.rejected ? { ...attempt, submitted: false } : pending;
  if (!result.ok) persistOrderAttempt(storage, key, next);
  return { result, attempt: next };
}
