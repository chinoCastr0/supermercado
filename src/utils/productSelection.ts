/**
 * Selección de productos entre páginas, sin descargar el catálogo.
 *
 * Dos modos excluyentes:
 * - "ids": filas marcadas a mano en cualquier página. Guarda la copia observada
 *   de cada producto (revision y label_version), que es la que se envía al
 *   servidor como precondición. Sobrevive a cambios de página, orden y filtro.
 *   Habilita todas las acciones (precio, borrado, marcado y carteles).
 * - "filter": «Seleccionar todos los pendientes» del filtro actual. No conoce
 *   los IDs: guarda el filtro, la cantidad vista y las exclusiones manuales.
 *   El servidor resuelve el conjunto al generar carteles y el lote congela qué
 *   se imprimió. Sólo habilita «Generar carteles»: cambiar precios, borrar o
 *   marcar exige ver la versión de cada producto. Cambiar búsqueda o estado
 *   la descarta.
 */
import type { LabelRequest, Product, ProductListFilters, ProductSort } from "../types/product";

export type ProductSelection =
  | { mode: "ids"; products: ReadonlyMap<number, Product> }
  | {
      mode: "filter";
      filters: ProductListFilters;
      excluded: ReadonlySet<number>;
      /** Pendientes del filtro al seleccionar (indicador del servidor). */
      matched: number;
    };

export const emptySelection: ProductSelection = { mode: "ids", products: new Map() };

export function sameFilters(left: ProductListFilters, right: ProductListFilters): boolean {
  return left.search.trim() === right.search.trim() && left.printStatus === right.printStatus;
}

/** Un producto pertenece a la selección por filtro si está pendiente y no fue excluido. */
export function isSelected(selection: ProductSelection, product: Product): boolean {
  if (selection.mode === "ids") return selection.products.has(product.id);
  return !product.printed && !selection.excluded.has(product.id);
}

/** En modo filtro sólo los pendientes pueden marcarse o excluirse. */
export function canToggle(selection: ProductSelection, product: Product): boolean {
  return selection.mode === "ids" || !product.printed;
}

export function selectionCount(selection: ProductSelection): number {
  return selection.mode === "ids"
    ? selection.products.size
    : Math.max(0, selection.matched - selection.excluded.size);
}

export function toggleProduct(selection: ProductSelection, product: Product): ProductSelection {
  return toggleMany(selection, [product], !isSelected(selection, product));
}

/** Marca o desmarca filas (una o la página visible) en el modo vigente. */
export function toggleMany(
  selection: ProductSelection,
  products: Product[],
  selected: boolean,
): ProductSelection {
  if (selection.mode === "ids") {
    const next = new Map(selection.products);
    products.forEach((product) =>
      selected ? next.set(product.id, product) : next.delete(product.id),
    );
    return { mode: "ids", products: next };
  }
  const excluded = new Set(selection.excluded);
  products
    .filter((product) => !product.printed)
    .forEach((product) => (selected ? excluded.delete(product.id) : excluded.add(product.id)));
  return { ...selection, excluded };
}

/** Reemplaza la selección manual por «todos los pendientes» del filtro actual. */
export function selectAllPending(filters: ProductListFilters, pending: number): ProductSelection {
  return { mode: "filter", filters: { ...filters }, excluded: new Set(), matched: pending };
}

/** Cambiar búsqueda o estado descarta la selección por filtro; la manual se conserva. */
export function syncWithFilters(
  selection: ProductSelection,
  filters: ProductListFilters,
): ProductSelection {
  return selection.mode === "filter" && !sameFilters(selection.filters, filters)
    ? emptySelection
    : selection;
}

/** Copias observadas para acciones con precondición de versión (sólo modo manual). */
export function explicitProducts(selection: ProductSelection): Product[] {
  return selection.mode === "ids" ? [...selection.products.values()] : [];
}

/** Quita identidades ya procesadas (borradas o confirmadas) de la selección manual. */
export function withoutIds(selection: ProductSelection, ids: Iterable<number>): ProductSelection {
  if (selection.mode === "filter") {
    return { ...selection, excluded: new Set([...selection.excluded, ...ids]) };
  }
  const next = new Map(selection.products);
  for (const id of ids) next.delete(id);
  return { mode: "ids", products: next };
}

/**
 * Pedido de carteles. Sin selección, equivale a «todos los pendientes» del
 * filtro visible, como antes, pero resuelto en el servidor.
 */
export function labelRequest(
  selection: ProductSelection,
  filters: ProductListFilters,
  sort: ProductSort,
): LabelRequest {
  if (selection.mode === "ids" && selection.products.size)
    return { kind: "ids", productIds: [...selection.products.keys()] };
  if (selection.mode === "filter")
    return { kind: "filter", filters: selection.filters, sort, excludeIds: [...selection.excluded] };
  return { kind: "filter", filters, sort, excludeIds: [] };
}
