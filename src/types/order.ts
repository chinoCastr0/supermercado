export type OrderWrite = {
  supplier: string; total: string; order_date: string; expected_date: string;
  delivered: boolean; payment_status: "paid" | "debt";
  payment_method: "cash" | "mp" | "mixed"; cash_amount: string; mp_amount: string;
  billing: "white" | "black"; notes: string;
};
export type Order = OrderWrite & {
  id: number; supplier_key: string; original_expected_date: string;
  arrived_date: string | null; reschedule_count: number;
  /** Revisión del servidor; se envía como expected_revision al modificar. */
  revision: number;
  cancelled_at: string | null;
};
export type OrderEvent = {
  id: number; sequence: number; kind: string; changes: string[];
  actor_id: string | null; occurred_at: string;
  before: Record<string, unknown> | null; after: Record<string, unknown>;
};
export type OrderTotals = {
  total: string; paid: string; debt: string; cash: string; mp: string;
  white: string; black: string; suppliers: { name: string; total: string }[];
};
/** Página del servidor: total cuenta todo el conjunto, items sólo la página. */
export type Paged<T> = { items: T[]; total: number; page: number; page_size: number };
/** Panel de pedidos agregado en SQL sobre todos los pedidos activos. */
export type OrderSummary = {
  today: string;
  due: Order[];
  ready: { date: string; cash: string; mp: string }[];
  overdue: { count: number; cash: string; mp: string };
  cancelled_count: number;
};
/** Totales del período; el detalle se pide paginado a /orders/period. */
export type OrderReport = OrderTotals & {
  start: string; end: string; order_count: number;
  weeks: (OrderTotals & { start: string; end: string })[];
  missed: { closing: string; orders: Order[] }[];
  income: string | null; estimated_profit: string | null; income_note: string;
};
