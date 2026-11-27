import test from "node:test";
import assert from "node:assert/strict";
import { addDays, businessDay, businessToday, formatOrderDate, formatOrderInstant, formatOrderMonth, isBusinessDay, monthDays, normalizeSupplier, orderWeek, percentage, shiftMonth, splitPayment } from "../src/utils/orders.ts";

test("lunes a sábado; domingo pertenece al siguiente día hábil", () => {
  assert.equal(isBusinessDay("2026-10-17"), true);
  assert.equal(isBusinessDay("2026-10-18"), false);
  assert.equal(businessDay("2026-10-18"), "2026-10-19");
  assert.deepEqual(orderWeek("2026-10-17"), { start: "2026-10-12", end: "2026-10-17" });
  assert.deepEqual(orderWeek("2026-10-18"), { start: "2026-10-19", end: "2026-10-24" });
  assert.deepEqual(orderWeek("2027-01-01"), { start: "2026-12-28", end: "2027-01-02" });
});
test("fechas de Buenos Aires y cambios de mes/año", () => {
  assert.equal(businessToday(new Date("2026-10-18T01:00:00Z")), "2026-10-17");
  assert.equal(addDays("2026-12-31", 1), "2027-01-01");
  assert.equal(shiftMonth("2026-01-31", 1), "2026-02-01");
  assert.equal(monthDays("2028-02-01").length, 29);
});
test("reparto exacto de centavos, incluso impares", () => {
  assert.deepEqual(splitPayment("100.01", "mixed"), { cash_amount: "50.00", mp_amount: "50.01" });
  assert.deepEqual(splitPayment("0.01", "mixed"), { cash_amount: "0.00", mp_amount: "0.01" });
  assert.deepEqual(splitPayment("100.01", "cash"), { cash_amount: "100.01", mp_amount: "0.00" });
  assert.deepEqual(splitPayment("100.01", "mp"), { cash_amount: "0.00", mp_amount: "100.01" });
});
test("porcentajes con cero, redondeo y totales grandes", () => {
  assert.equal(percentage("0.00", "0.00"), "0.0");
  assert.equal(percentage("1.00", "3.00"), "33.3");
  assert.equal(percentage("2.00", "3.00"), "66.7");
  assert.equal(percentage("9999999999999999.00", "19999999999999998.00"), "50.0");
});
test("proveedores agrupados sin acentos ni mayúsculas", () => {
  assert.equal(normalizeSupplier("  Café PÉREZ "), normalizeSupplier("CAFE PEREZ"));
});
test("fechas de pedidos como dd/mm/aaaa con día de la semana", () => {
  assert.equal(formatOrderDate("2026-11-23"), "Lunes 23/11/2026");
  assert.equal(formatOrderDate("2026-11-29"), "Domingo 29/11/2026");
  assert.equal(formatOrderDate(null), "");
  assert.equal(formatOrderMonth("2026-11-23"), "11/2026");
  // 02:30 UTC del viernes es todavía jueves en Buenos Aires.
  assert.equal(formatOrderInstant("2026-11-27T02:30:00Z"), "Jueves 26/11/2026 23:30");
  assert.equal(formatOrderInstant("no-fecha"), "Sin fecha");
});
