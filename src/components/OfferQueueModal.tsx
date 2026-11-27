/** La confirmación se separa de generar o descargar para no perder ofertas sin imprimir. */
import { useEffect, useRef, useState } from "react";
import { offersApi } from "../api/offers";
import { HttpError } from "../api/http";
import { sheetCount, ticketCount, type OfferItem } from "../utils/offerQueue";
import { Modal } from "./Modal";
import { PdfPreview } from "./PdfPreview";
import { Icon } from "./Icon";

export function OfferQueueModal({ items, onChange, onClose }: { items: OfferItem[]; onChange: (items: OfferItem[]) => void; onClose: () => void }) {
  const [preview, setPreview] = useState<{ url: string; filename: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [failed, setFailed] = useState<number | null>(null);
  const [dirty, setDirty] = useState<Set<number>>(new Set());
  const mounted = useRef(false);
  const pending = useRef(false);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview.url); }, [preview]);
  const change = (next: OfferItem[]) => {
    onChange(next);
    setFailed(null); setError("");
  };
  const generate = async () => {
    if (pending.current) return;
    pending.current = true; setBusy(true); setError(""); setFailed(null);
    try {
      const result = await offersApi.generateTickets(items.map(({ product_id, promo_text, copies }) => ({ product_id, promo_text, copies })));
      if (mounted.current) setPreview({ url: URL.createObjectURL(result.blob), filename: result.filename });
    } catch (cause) {
      if (!mounted.current) return;
      setError(cause instanceof Error ? cause.message : "No se pudo generar el PDF.");
      if (cause instanceof HttpError) {
        const body = cause.body as { detail?: { item_index?: number } } | null;
        if (typeof body?.detail?.item_index === "number") setFailed(body.detail.item_index);
      }
    } finally { pending.current = false; if (mounted.current) setBusy(false); }
  };
  return <Modal titleId="offer-queue-title" onClose={onClose} isBusy={busy} className="label-preview-modal">
    <div className="modal-header"><h2 id="offer-queue-title">Ofertas pendientes</h2><button onClick={onClose} disabled={busy} aria-label="Cerrar"><Icon name="close" /></button></div>
    <p>{ticketCount(items)} tickets · {sheetCount(items)} hojas A4 (4 por hoja)</p>
    {error && <p role="alert">{error}</p>}
    {preview ? <>
      <PdfPreview url={preview.url} filename={preview.filename} title="Vista previa de ofertas" />
      <p>¿Se imprimieron las ofertas?</p>
      <div className="modal-actions">
        <button className="button secondary" onClick={() => setPreview(null)}>No, conservar la cola</button>
        <button className="button primary" onClick={() => {
          try { change([]); onClose(); } catch (cause) { setError(cause instanceof Error ? cause.message : "No se pudo vaciar la cola."); }
        }}>Sí, se imprimieron</button>
      </div>
    </> : <>
      <fieldset disabled={busy} className="offer-queue-items">
        {items.map((item, index) => <OfferRow key={`${index}:${item.product_id}:${item.promo_text}:${item.copies}`} item={item} locked={dirty.size > 0 && !dirty.has(index)} failed={failed === index}
          onDirty={() => setDirty(previous => new Set(previous).add(index))}
          onSave={next => { change(items.map((row, i) => i === index ? next : row)); setDirty(new Set()); }}
          onRemove={() => { change(items.filter((_, i) => i !== index)); setDirty(previous => new Set([...previous].filter(i => i !== index).map(i => i > index ? i - 1 : i))); }} />)}
      </fieldset>
      <div className="modal-actions"><button className="button danger" disabled={busy || !items.length} onClick={() => {
        if (!window.confirm("¿Vaciar todas las ofertas pendientes?")) return;
        try { change([]); setDirty(new Set()); } catch (cause) { setError(cause instanceof Error ? cause.message : "No se pudo vaciar la cola."); }
      }}>Vaciar cola</button><button className="button primary" disabled={busy || !items.length || dirty.size > 0} onClick={() => void generate()}>{busy ? "Generando…" : "Generar PDF"}</button></div>
      {dirty.size > 0 && <p>Guardá las entradas editadas antes de generar el PDF.</p>}
    </>}
  </Modal>;
}

function OfferRow({ item, locked, failed, onSave, onRemove, onDirty }: { item: OfferItem; locked: boolean; failed: boolean; onSave: (item: OfferItem) => void; onRemove: () => void; onDirty: () => void }) {
  const [text, setText] = useState(item.promo_text);
  const [copies, setCopies] = useState(String(item.copies));
  const [error, setError] = useState("");
  return <form inert={locked} className="offer-queue-row" onSubmit={event => {
    event.preventDefault();
    try { onSave({ ...item, promo_text: text, copies: Number(copies) }); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "No se pudo guardar."); }
  }}>
    <h3>{item.name}</h3>
    {failed && <p role="alert">Este producto no se puede imprimir. Corregí sus datos o quitá esta entrada.</p>}
    <label>Promoción de {item.name}<textarea required maxLength={500} value={text} onChange={event => { setText(event.target.value); onDirty(); }} /></label>
    <label>Copias de {item.name}<input required type="number" min={1} max={1000} step={1} value={copies} onChange={event => { setCopies(event.target.value); onDirty(); }} /></label>
    {error && <p role="alert">{error}</p>}
    <div className="modal-actions"><button className="button secondary" type="submit">Guardar entrada</button><button className="button danger" type="button" onClick={() => { try { onRemove(); } catch (cause) { setError(String(cause)); } }}>Quitar entrada</button></div>
  </form>;
}
