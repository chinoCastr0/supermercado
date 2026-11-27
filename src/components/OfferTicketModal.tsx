/** Agrega ofertas a la cola sin generar un PDF inmediato. */
import { Icon } from "./Icon";
import { useState } from "react";
import type { FormEvent } from "react";
import { normalizeQueue, type OfferItem } from "../utils/offerQueue";
import type { Product } from "../types/product";
import { Modal } from "./Modal";


export function OfferTicketModal({ product, onClose, onAdd }: { product: Product; onClose: () => void; onAdd: (item: OfferItem) => void }) {
  const [promoText, setPromoText] = useState("");
  const [copies, setCopies] = useState("1");
  const [error, setError] = useState<string | null>(null);
  const add = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    try { onAdd(normalizeQueue([{ product_id: product.id, name: product.name, promo_text: promoText, copies: Number(copies) }])[0]); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "No se pudo guardar la oferta."); }
  };
  return <Modal isBusy={false} titleId="offer-ticket-title" onClose={onClose}
    className="offer-ticket-modal">
    <div className="modal-header">
      <div>
        <span className="modal-kicker">A4 APAISADA · 2 × 2</span>
        <h2 id="offer-ticket-title">Crear oferta</h2>
      </div>
      <button type="button" onClick={onClose} aria-label="Volver al producto">
          <Icon name="close" />
        </button>
    </div>
    <p className="modal-description">{product.name}. El ticket usa los datos guardados del producto y su precio por kg, litro o unidad.</p>
    <form aria-describedby={error ? "offerticketmodal-error" : undefined} onSubmit={add}>
      <label>Texto de la promoción
        <textarea autoFocus required maxLength={500} rows={3} value={promoText}
          onChange={(event) => setPromoText(event.target.value)}
          placeholder="Ej. 2x1, Antes $500 Ahora $350, 20% OFF" />
      </label>
      <label>Copias
        <input type="number" required min={1} max={1000} step={1} value={copies}
          onChange={(event) => setCopies(event.target.value)} />
      </label>
      {error && <p id="offerticketmodal-error" className="form-error" role="alert">{error}</p>}
      <div className="modal-actions">
        <button className="button secondary" type="button" onClick={onClose}>Volver al producto</button>
        <button className="button primary" type="submit">Agregar a la cola</button>
      </div>
    </form>
  </Modal>;
}
