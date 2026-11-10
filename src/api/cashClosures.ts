/** Adaptador HTTP de cierres diarios. Toda escritura envía la revisión vista (0 = sin crear). */
import { request } from "./http";
import type { Amounts } from "../utils/cashClosure";
export type Closure = { date: string; amounts: Amounts; total: string; sales_total: string; difference: string; status: "draft" | "confirmed"; confirmed_at: string | null; revision: number };
export type ClosureEvent = { id: number; kind: "confirmed" | "reopened" | "legacy"; actor_id: string | null; occurred_at: string; revision: number; snapshot: Closure };
const base = (date: string) => `/cash-closures/${date}`;
const json = (method: string, body: unknown) => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
export const closuresApi = {
  get: (date: string) => request<Closure>(base(date)),
  history: (date: string, afterRevision = 0) => request<ClosureEvent[]>(`${base(date)}/history?after_revision=${afterRevision}&limit=100`),
  save: (date: string, amounts: Amounts, expectedRevision: number) =>
    request<Closure>(base(date), json("PUT", { amounts, expected_revision: expectedRevision })),
  /** Guarda y confirma exactamente estos importes en una sola operación. */
  confirm: (date: string, amounts: Amounts, expectedRevision: number) =>
    request<Closure>(`${base(date)}/confirm`, json("POST", { amounts, expected_revision: expectedRevision })),
  reopen: (date: string, expectedRevision: number) =>
    request<Closure>(`${base(date)}/reopen`, json("POST", { expected_revision: expectedRevision })),
};
