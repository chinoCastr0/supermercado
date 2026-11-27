import { useState } from "react";
import { addOffer, normalizeQueue, offerQueueKey, readOfferQueue, type OfferItem } from "../utils/offerQueue";
/** AuthGate remonta por organizacion; solo una accion explicita persiste cambios. */
export function useOfferQueue(orgId: string) {
  const [initial] = useState(() => {
    try { return { items: readOfferQueue(localStorage, orgId), error: "" }; }
    catch { return { items: [] as OfferItem[], error: "No se pudo leer la cola guardada. No se sobrescribira su contenido." }; }
  });
  const [items, setItems] = useState(initial.items);
  const replace = (next: OfferItem[]) => {
    if (initial.error) throw new Error(initial.error);
    const normalized = normalizeQueue(next);
    // Un error de almacenamiento no debe simular un guardado exitoso.
    localStorage.setItem(offerQueueKey(orgId), JSON.stringify(normalized));
    setItems(normalized);
  };
  return { items, error: initial.error, replace, add: (item: OfferItem) => replace(addOffer(items, item)) };
}
