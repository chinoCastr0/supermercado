/**
 * Adaptador del inventario y carteles; transporte compartido en api/http.
 * Los tipos T son contratos estáticos; request no valida el JSON en ejecución.
 * page pide una sola página ordenada en servidor con sus indicadores; nunca
 * se descarga el catálogo completo.
 */
import type {
  BatchConfirmation,
  BulkDeleteResult,
  BulkPriceConflict,
  BulkPriceResult,
  BulkProductRevision,
  GeneratedLabels,
  LabelRequest,
  LabelWarning,
  Product,
  ProductImportResult,
  ProductPage,
  ProductPayload,
  ProductQuery,
} from "../types/product";
import { buildProductPageQuery } from "../utils/productSearch";

import { API_URL, authFetch, readError, request } from "./http";
// Compatibilidad para consumidores existentes; clientes nuevos importan http.
export { API_URL, authFetch, extractErrorMessage, readError, request, HttpError } from "./http";

export class BulkPriceConflictError extends Error {
  conflicts: BulkPriceConflict[];

  constructor(message: string, conflicts: BulkPriceConflict[]) {
    super(message);
    this.name = "BulkPriceConflictError";
    this.conflicts = conflicts;
  }
}

/** PDF y metadatos del lote; las advertencias viajan en encabezados. */
async function readLabels(response: Response): Promise<GeneratedLabels> {
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const filename =
    disposition.match(/filename="([^"]+)"/)?.[1] ?? "carteles-precios.pdf";
  const warningsHeader = response.headers.get("X-Print-Warnings");
  let warnings: LabelWarning[] = [];
  if (warningsHeader) {
    try {
      warnings = JSON.parse(warningsHeader) as LabelWarning[];
    } catch {
      warnings = [];
    }
  }
  return {
    blob: await response.blob(),
    batchId: response.headers.get("X-Print-Batch-Id") ?? "",
    productCount: Number(response.headers.get("X-Print-Product-Count") ?? 0),
    filename,
    warnings,
  };
}

export const productsApi = {
  /** Una página ordenada en servidor, con total e indicadores del filtro completo. */
  page(query: ProductQuery): Promise<ProductPage> {
    return request<ProductPage>(`/products/page?${buildProductPageQuery(query)}`);
  },

  /** Búsqueda acotada para elegir un producto de referencia; nunca recorre todo. */
  search(term: string, limit = 8): Promise<Product[]> {
    const params = new URLSearchParams({
      search: term.trim(),
      skip: "0",
      limit: String(limit),
    });
    return request<Product[]>(`/products?${params.toString()}`);
  },

  /** Distingue ausencia (null) de fallos de red o del servidor. */
  async findByBarcode(barcode: string): Promise<Product | null> {
    const response = await authFetch(
      `${API_URL}/products/by-barcode?barcode=${encodeURIComponent(barcode)}`,
    );
    if (response.status === 404) return null;
    if (!response.ok) throw new Error(await readError(response));
    return response.json() as Promise<Product>;
  },

  /** Envía alta o edición; las ediciones deben incluir expected_revision. */
  save(payload: ProductPayload, productId?: number): Promise<Product> {
    return request(`/products${productId ? `/${productId}` : ""}`, {
      method: productId ? "PUT" : "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  },

  /** Solicita el borrado definitivo de una identidad. */
  remove(productId: number): Promise<void> {
    return request(`/products/${productId}`, { method: "DELETE" });
  },

  /** Conserva los detalles del conflicto para identificar revisiones obsoletas. */
  async bulkUpdatePrice(
    price: string,
    products: BulkProductRevision[],
  ): Promise<BulkPriceResult> {
    const response = await authFetch(`${API_URL}/products/bulk-price`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ price, products }),
    });
    if (response.status === 409) {
      const data = (await response.json()) as {
        detail?: {
          message?: string;
          conflicts?: BulkPriceConflict[];
        };
      };
      throw new BulkPriceConflictError(
        data.detail?.message ?? "Hay productos desactualizados.",
        data.detail?.conflicts ?? [],
      );
    }
    if (!response.ok) throw new Error(await readError(response));
    return response.json() as Promise<BulkPriceResult>;
  },

  /** Envía una selección que el servidor procesa dentro de una transacción. */
  bulkDelete(productIds: number[]): Promise<BulkDeleteResult> {
    return request("/products/bulk", {
      method: "DELETE",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ product_ids: productIds }),
    });
  },

  /** Adjunta el archivo como multipart sin fijar manualmente su boundary. */
  import(file: File): Promise<ProductImportResult> {
    const body = new FormData();
    body.append("file", file);
    return request("/products/import", { method: "POST", body });
  },

  /** Descarga el binario de caja y libera la URL temporal después del clic. */
  async exportRegister(): Promise<void> {
    const response = await authFetch(`${API_URL}/products/export/register`);
    if (!response.ok) throw new Error(await readError(response));

    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = url;
    link.download = "PRESUR1.DAT";
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1_000);
  },

  /**
   * Genera el lote (snapshot durable) y descarga su PDF. Si el servidor guardó
   * el lote pero falló el render (500 label_render_failed), reintenta una vez
   * la descarga del mismo lote: nunca crea un segundo lote.
   */
  async generateLabels(selection: LabelRequest): Promise<GeneratedLabels> {
    const body = selection.kind === "ids"
      ? { product_ids: selection.productIds }
      : {
          selection: {
            filter: { search: selection.filters.search.trim(), print_status: selection.filters.printStatus },
            sort: selection.sort,
            exclude_ids: selection.excludeIds,
          },
        };
    const response = await authFetch(`${API_URL}/labels/generate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (response.ok) return readLabels(response);
    type RenderFailure = { code?: string; batch_id?: string };
    const detail = await response.clone().json()
      .then((body: { detail?: RenderFailure }) => body.detail ?? null)
      .catch(() => null);
    if (response.status === 500 && detail?.code === "label_render_failed" && detail.batch_id) {
      const retry = await authFetch(`${API_URL}/labels/batches/${detail.batch_id}/pdf`);
      if (retry.ok) return readLabels(retry);
      throw new Error(`El lote ${detail.batch_id} quedó guardado pero no se pudo descargar su PDF. ${await readError(retry)}`);
    }
    throw new Error(await readError(response));
  },

  /** Confirma lo impreso usando el identificador persistente del lote. */
  confirmLabelBatch(batchId: string): Promise<BatchConfirmation> {
    return request(`/labels/batches/${batchId}/confirm`, { method: "POST" });
  },

  /** Congela las versiones observadas; el servidor valida toda la selección. */
  setPrintStatus(products: Pick<Product, "id" | "label_version">[], printed: boolean) {
    return request<{ updated_count: number }>("/labels/status", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ products: products.map(product => ({ id: product.id, expected_label_version: product.label_version })), printed }),
    });
  },
};
