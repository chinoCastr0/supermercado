import { useRef, useState } from "react";
import { persistOrderAttempt, restoreOrderAttempt, submitOrderAttempt, type OrderAttempt } from "../utils/orderCreation";
import type { Order, OrderWrite } from "../types/order";
import type { OrderBase, OrderSaveResult } from "../hooks/useOrders";
import { orderConflictFields, orderDraft, type RevisionConflict } from "../utils/conflicts";
import { businessToday, formatOrderDate, isBusinessDay, splitPayment } from "../utils/orders";
import { moneyCents, normalizeMoneyInput } from "../utils/money";
import { Modal } from "./Modal";
import { OrderDatePicker } from "./OrderDatePicker";

export function OrderForm({ order, storageKey, suppliers, busy, error, onClose, onSave }: {
  order: Order | null; storageKey: string; suppliers: string[]; busy: boolean; error: string; onClose: () => void;
  onSave: (value: OrderWrite, base?: OrderBase, clientId?: string) => Promise<OrderSaveResult>;
}) {
  const [restored] = useState(() => {
    try { return { attempt: order ? null : restoreOrderAttempt(sessionStorage, storageKey), error: "" }; }
    catch { return { attempt: null, error: "No se pudo recuperar el borrador guardado. Revisá el almacenamiento del navegador antes de crear otro pedido." }; }
  });
  const [attempt, setAttempt] = useState<OrderAttempt | null>(restored.attempt);
  const submitting = useRef(false);
  const [deleted, setDeleted] = useState(false);
  // base: revisión del servidor sobre la que se edita. Sólo cambia por decisión explícita del usuario.
  const [base, setBase] = useState<OrderBase | undefined>(() => order ? { id: order.id, revision: order.revision } : undefined);
  const [conflict, setConflict] = useState<RevisionConflict<Order> | null>(null);
  const [form, setForm] = useState<OrderWrite>(() => order ? orderDraft(order) : restored.attempt?.draft ?? { supplier: "", total: "", order_date: businessToday(), expected_date: "", delivered: false, payment_status: "debt", payment_method: "cash", cash_amount: "0.00", mp_amount: "0.00", billing: "white", notes: "" });
  const [validation, setValidation] = useState("");
  const changeForm = (next: OrderWrite) => {
    if (attempt?.submitted || restored.error) return;
    setForm(next);
    if (!order) {
      const draft = { clientId: attempt?.clientId ?? crypto.randomUUID(), draft: next, submitted: false };
      setAttempt(draft);
      try { persistOrderAttempt(sessionStorage, storageKey, draft); }
      catch { setValidation("No se pudo guardar el borrador en este navegador. No se enviará hasta poder conservarlo."); }
    }
  };
  const set = <K extends keyof OrderWrite>(key: K, value: OrderWrite[K]) => changeForm({ ...form, [key]: value });
  const changePayment = (total: string, method: OrderWrite["payment_method"]) => {
    const normalized = normalizeMoneyInput(total);
    changeForm({ ...form, total, payment_method: method, ...(normalized ? splitPayment(normalized, method) : {}) });
  };
  const submit = async (event: React.FormEvent) => {
    event.preventDefault(); setValidation("");
    if (submitting.current || restored.error) return;
    const total = normalizeMoneyInput(form.total);
    const amount = (value: string) => /^0([.,]0{1,2})?$/.test(value.trim()) ? "0.00" : normalizeMoneyInput(value);
    if (!total) { setValidation("Ingresá un total mayor que cero, con hasta dos decimales."); return; }
    if (!form.expected_date || form.expected_date < form.order_date || !isBusinessDay(form.expected_date)) { setValidation("Elegí una llegada de lunes a sábado, no anterior al pedido."); return; }
    const parts = form.payment_method === "mixed" ? { cash_amount: amount(form.cash_amount), mp_amount: amount(form.mp_amount) } : splitPayment(total, form.payment_method);
    if (!parts.cash_amount || !parts.mp_amount || moneyCents(parts.cash_amount) + moneyCents(parts.mp_amount) !== moneyCents(total)) { setValidation("Efectivo y Mercado Pago deben sumar exactamente el total."); return; }
    submitting.current = true;
    try {
      const payload = { ...form, supplier: form.supplier.trim(), total, cash_amount: parts.cash_amount, mp_amount: parts.mp_amount };
      let result: OrderSaveResult;
      if (base) result = await onSave(payload, base);
      else {
        const original = attempt?.submitted ? attempt : { clientId: attempt?.clientId ?? crypto.randomUUID(), draft: payload, submitted: false };
        // Congelar también en memoria antes de esperar la red.
        setAttempt({ ...original, submitted: true });
        setForm(original.draft);
        const saved = await submitOrderAttempt(sessionStorage, storageKey, original, (draft, id) => onSave(draft, undefined, id));
        setAttempt(saved.attempt);
        result = saved.result;
      }
      if (result.ok) onClose();
      else {
        if (result.conflict) setConflict(result.conflict);
        setDeleted(Boolean(result.deleted));
      }
    } catch {
      setValidation("No se pudo completar o conservar el intento. El borrador sigue disponible; reintentá sin cambiar su contenido.");
    } finally { submitting.current = false; }
  };
  const current = conflict?.current ?? null;
  const resolve = (choice: "current" | "mine") => {
    if (!current) return;
    if (choice === "current") setForm(orderDraft(current));
    setBase({ id: current.id, revision: current.revision });
    setConflict(null);
  };
  return <Modal titleId="order-form-title" isBusy={busy} onClose={onClose}>
    <div className="modal-header"><h2 id="order-form-title">{order ? "Editar pedido" : "Nuevo pedido"}</h2><button disabled={busy} onClick={onClose} aria-label="Cerrar">×</button></div>
    <form className="orders-form" onSubmit={submit}>
      {attempt?.submitted && <p role="status">Este intento está pendiente de confirmación. Reintentá para recuperar el pedido original. Cerrar o recargar conserva el borrador y su identificador.</p>}
      {deleted && <button type="button" className="button secondary" disabled={busy} onClick={() => {
        const fresh = { clientId: crypto.randomUUID(), draft: form, submitted: false };
        try {
          persistOrderAttempt(sessionStorage, storageKey, fresh);
          setAttempt(fresh); setDeleted(false); setValidation("");
        } catch { setValidation("No se pudo conservar el nuevo borrador."); }
      }}>El pedido anterior fue eliminado: iniciar otro con estos datos</button>}
      {restored.error && <p role="alert">{restored.error}</p>}
      <fieldset disabled={busy || Boolean(attempt?.submitted) || Boolean(restored.error)} className="orders-fields">
        <label>Proveedor<input autoFocus required maxLength={255} list="order-suppliers" value={form.supplier} onChange={e => set("supplier", e.target.value)} /></label>
        <datalist id="order-suppliers">{suppliers.map(s => <option key={s} value={s} />)}</datalist>
        <label>Monto total<input disabled={Boolean(order && form.payment_status === "paid")} required inputMode="decimal" value={form.total} onChange={e => changePayment(e.target.value, form.payment_method)} /></label>
        <label>Fecha del pedido<input required type="date" value={form.order_date} onChange={e => set("order_date", e.target.value)} /></label>
        <OrderDatePicker value={form.expected_date} min={form.order_date} onChange={value => set("expected_date", value)} />
        {order && <p>Prevista original: {formatOrderDate(order.original_expected_date)} · Reprogramaciones: {order.reschedule_count}</p>}
        <label>Entrega<select value={String(form.delivered)} onChange={e => set("delivered", e.target.value === "true")}><option value="false">No llegó</option><option value="true">Llegó</option></select></label>
        <label>Pago<select disabled={Boolean(order)} value={form.payment_status} onChange={e => set("payment_status", e.target.value as OrderWrite["payment_status"])}><option value="debt">Deuda</option><option value="paid" disabled>Pagado (requiere confirmaci?n de pago)</option></select></label>
        <label>Medio de pago<select disabled={Boolean(order && form.payment_status === "paid")} value={form.payment_method} onChange={e => changePayment(form.total, e.target.value as OrderWrite["payment_method"])}><option value="cash">Efectivo</option><option value="mp">Mercado Pago</option><option value="mixed">Mitad y mitad / personalizado</option></select></label>
        {form.payment_method === "mixed" && <div className="orders-split">
          <label>Efectivo<input disabled={Boolean(order && form.payment_status === "paid")} required inputMode="decimal" value={form.cash_amount} onChange={e => set("cash_amount", e.target.value)} /></label>
          <label>Mercado Pago<input disabled={Boolean(order && form.payment_status === "paid")} required inputMode="decimal" value={form.mp_amount} onChange={e => set("mp_amount", e.target.value)} /></label>
          <small>Inicialmente 50/50; podés editar ambos importes. Si hay un centavo impar se asigna a MP.</small>
        </div>}
        <label>Facturación<select value={form.billing} onChange={e => set("billing", e.target.value as OrderWrite["billing"])}><option value="white">Blanco — con factura</option><option value="black">Negro — sin factura</option></select></label>
        <label>Notas<textarea maxLength={10000} value={form.notes} onChange={e => set("notes", e.target.value)} /></label>
      </fieldset>
      {conflict ? <div className="conflict-panel" role="alert">
        <p><strong>{conflict.message}</strong> Tu borrador sigue en el formulario.</p>
        {current ? <>
          <p>Diferencias entre tu borrador y los datos actuales del pedido:</p>
          <ul>{orderConflictFields(form, current).map(field => <li key={field.key}>{field.label}: actual «{field.current}» · tu borrador «{field.mine}»</li>)}</ul>
          <div className="conflict-actions">
            <button type="button" className="button secondary" disabled={busy} onClick={() => resolve("current")}>Descartar mi borrador y cargar los datos actuales</button>
            <button type="button" className="button secondary" disabled={busy} onClick={() => resolve("mine")}>Mantener mi borrador para guardarlo sobre los datos actuales</button>
          </div>
        </> : <p>Recargá los pedidos para ver los datos actuales.</p>}
      </div> : (validation || error) && <p className="notice error" role="alert">{validation || error}</p>}
      <div className="orders-toolbar"><button type="button" className="button secondary" disabled={busy} onClick={onClose}>Cerrar</button><button className="button primary" disabled={busy || Boolean(conflict) || Boolean(restored.error)} aria-busy={busy}>{attempt?.submitted ? "Reintentar creación" : "Guardar pedido"}</button></div>
    </form>
  </Modal>;
}
