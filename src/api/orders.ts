import { request } from "./http";
import type { Order, OrderEvent, OrderReport, OrderSummary, OrderWrite, Paged } from "../types/order";
const json = (method: string, body: unknown) => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
export const ordersApi = {
  /** Activos cuya llegada prevista (proyectada) cae en la ventana; máximo 63 días. */
  list: (from: string, to: string) => request<Order[]>(`/orders?expected_from=${from}&expected_to=${to}`),
  summary: () => request<OrderSummary>("/orders/summary"),
  cancelled: (page: number, pageSize = 20) => request<Paged<Order>>(`/orders/cancelled?page=${page}&page_size=${pageSize}`),
  period: (start: string, end: string, page: number, pageSize = 20) =>
    request<Paged<Order>>(`/orders/period?start=${start}&end=${end}&page=${page}&page_size=${pageSize}`),
  history: (id: number, after = 0) => request<OrderEvent[]>(`/orders/${id}/history?after_sequence=${after}&limit=100`),
  pay: (id: number, expectedRevision: number) => request<Order>(`/orders/${id}/pay`, json("POST", { expected_revision: expectedRevision })),
  suppliers: () => request<string[]>("/orders/suppliers"),
  create: (body: OrderWrite, clientId: string) => request<Order>("/orders", json("POST", { ...body, client_id: clientId })),
  // Las modificaciones exigen la revisión vista; una vieja responde 409 revision_conflict.
  update: (id: number, body: OrderWrite, expectedRevision: number) =>
    request<Order>(`/orders/${id}`, json("PUT", { ...body, expected_revision: expectedRevision })),
  remove: (id: number, expectedRevision: number) =>
    request<Order>(`/orders/${id}/cancel`, json("POST", { expected_revision: expectedRevision })),
  delivery: (id: number, delivered: boolean, expectedRevision: number) =>
    request<Order>(`/orders/${id}/delivery`, json("PATCH", { delivered, expected_revision: expectedRevision })),
  report: (period: "week" | "month", date: string) => request<OrderReport>(`/orders/reports?period=${period}&date=${date}`),
};
