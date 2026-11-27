import { useState } from "react";
import { businessToday, formatOrderDate, formatOrderMonth, isBusinessDay, monthDays, shiftMonth } from "../utils/orders";

/** Calendario propio: los domingos no son opciones seleccionables. */
export function OrderDatePicker({ value, min, onChange }: { value: string; min: string; onChange: (value: string) => void }) {
  const [month, setMonth] = useState(value || min || businessToday());
  const days = monthDays(month);
  const offset = (new Date(`${days[0]}T12:00:00Z`).getUTCDay() + 6) % 7;
  return <fieldset className="order-date-picker">
    <legend>Llegada esperada (obligatoria)</legend>
    <p aria-live="polite">{value ? formatOrderDate(value) : "Elegí un día"}</p>
    <div className="orders-toolbar">
      <button type="button" className="button sm" aria-label="Mes anterior de llegada" onClick={() => setMonth(shiftMonth(month, -1))}>←</button>
      <strong>{formatOrderMonth(month)}</strong>
      <button type="button" className="button sm" aria-label="Mes siguiente de llegada" onClick={() => setMonth(shiftMonth(month, 1))}>→</button>
    </div>
    <div className="order-date-grid">
      {["Lu", "Ma", "Mi", "Ju", "Vi", "Sá", "Do"].map(d => <small key={d}>{d}</small>)}
      {Array.from({ length: offset }, (_, i) => <span key={`empty-${i}`} />)}
      {days.map(day => <button type="button" key={day} disabled={!isBusinessDay(day) || day < min} aria-label={`${formatOrderDate(day)}${!isBusinessDay(day) ? ", cerrado" : ""}`} aria-pressed={value === day} onClick={() => onChange(day)}>{day.slice(8)}</button>)}
    </div>
    <small>Domingos cerrado.</small>
  </fieldset>;
}
