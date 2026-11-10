import { moneyCents, moneyFromCents } from "./money.ts";

export const paymentLabels = { cash: "Efectivo", mp: "Mercado Pago", mixed: "Efectivo + Mercado Pago" };

export function businessToday(now = new Date()): string {
  const parts = new Intl.DateTimeFormat("en-CA", { timeZone: "America/Argentina/Buenos_Aires", year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(now);
  const part = (key: string) => parts.find(p => p.type === key)!.value;
  return `${part("year")}-${part("month")}-${part("day")}`;
}
export function addDays(value: string, days: number): string {
  const date = new Date(`${value}T12:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}
export function isBusinessDay(value: string): boolean {
  return new Date(`${value}T12:00:00Z`).getUTCDay() !== 0;
}
export function businessDay(value: string): string {
  return isBusinessDay(value) ? value : addDays(value, 1);
}
export function orderWeek(value: string): { start: string; end: string } {
  const day = businessDay(value);
  const start = addDays(day, 1 - new Date(`${day}T12:00:00Z`).getUTCDay());
  return { start, end: addDays(start, 5) };
}
export function monthDays(value: string): string[] {
  const first = value.slice(0, 7) + "-01";
  const days: string[] = [];
  for (let date = first; date.slice(0, 7) === first.slice(0, 7); date = addDays(date, 1)) days.push(date);
  return days;
}
export function shiftMonth(value: string, offset: number): string {
  const day = new Date(`${value.slice(0, 7)}-01T12:00:00Z`);
  day.setUTCMonth(day.getUTCMonth() + offset);
  return day.toISOString().slice(0, 10);
}
export function normalizeSupplier(value: string): string {
  return value.trim().toLowerCase().normalize("NFKD").replace(/\p{M}/gu, "");
}
export function splitPayment(total: string, method: "cash" | "mp" | "mixed") {
  const cents = moneyCents(total);
  const cash = method === "cash" ? cents : method === "mp" ? 0n : cents / 2n;
  return { cash_amount: moneyFromCents(cash), mp_amount: moneyFromCents(cents - cash) };
}
export function percentage(value: string, total: string): string {
  const denominator = moneyCents(total);
  if (!denominator) return "0.0";
  const tenths = (moneyCents(value) * 1000n + denominator / 2n) / denominator;
  return `${tenths / 10n}.${tenths % 10n}`;
}
