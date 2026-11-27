/** Cola transitoria identificada por producto y texto. */
export type OfferItem = { product_id: number; name: string; promo_text: string; copies: number };
export const offerQueueKey = (orgId: string) => {
  if (!orgId) throw new Error("Se necesita una organizacion activa.");
  return 'offer-queue:v1:' + orgId;
};
export const ticketCount = (items: OfferItem[]) => items.reduce((sum, item) => sum + item.copies, 0);
export const sheetCount = (items: OfferItem[]) => Math.ceil(ticketCount(items) / 4);
export function normalizeQueue(items: OfferItem[]): OfferItem[] {
  const result: OfferItem[] = [];
  for (const item of items) {
    if (!item || !Number.isSafeInteger(item.product_id) || item.product_id < 1 || typeof item.name !== "string" || typeof item.promo_text !== "string") throw new Error("Entrada de oferta no valida.");
    const text = item.promo_text.trim();
    if (!text || text.length > 500 || !Number.isInteger(item.copies) || item.copies < 1 || item.copies > 1000) throw new Error("La promocion debe tener de 1 a 500 caracteres y entre 1 y 1000 copias.");
    const existing = result.find(row => row.product_id === item.product_id && row.promo_text === text);
    if (existing) existing.copies += item.copies;
    else result.push({ ...item, promo_text: text });
  }
  if (result.length > 100 || ticketCount(result) > 1000) throw new Error("La cola admite hasta 100 entradas y 1000 tickets en total.");
  return result;
}
export const addOffer = (items: OfferItem[], item: OfferItem) => normalizeQueue([...items, item]);
export function readOfferQueue(storage: Pick<Storage, "getItem">, orgId: string): OfferItem[] {
  const value: unknown = JSON.parse(storage.getItem(offerQueueKey(orgId)) ?? "[]");
  if (!Array.isArray(value)) throw new Error("La cola guardada no es valida.");
  return normalizeQueue(value);
}
