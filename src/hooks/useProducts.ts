/**
 * Estado remoto y operaciones del inventario para React.
 * Sólo se mantiene la página visible y los indicadores del filtro completo,
 * calculados por el servidor. Los contadores de carga descartan respuestas
 * antiguas, pero no cancelan fetch. Las mutaciones pueden completarse aunque
 * falle la recarga posterior del listado.
 */
import { useCallback, useRef, useState } from "react";
import { BulkPriceConflictError, productsApi } from "../api/products";
import type {
  BulkProductRevision,
  GeneratedLabels,
  LabelRequest,
  Notice,
  Product,
  ProductPage,
  ProductPayload,
  ProductQuery,
} from "../types/product";

/** Conserva el mensaje de Error y usa un texto seguro para otros rechazos. */
function errorMessage(error: unknown, fallback: string) {
  return error instanceof Error ? error.message : fallback;
}

export const PRODUCT_PAGE_SIZE = 10;
const emptyPage: ProductPage = {
  items: [], total: 0, page: 1, page_size: PRODUCT_PAGE_SIZE, sort: "updated-desc",
  summary: { total: 0, pending: 0 },
};

/** Expone la página, estados de operación, avisos y comandos del inventario. */
export function useProducts() {
  const [page, setPage] = useState<ProductPage>(emptyPage);
  const products = page.items;
  const [isLoading, setIsLoading] = useState(true);
  const [isSaving, setIsSaving] = useState(false);
  const [isExporting, setIsExporting] = useState(false);
  const [isGeneratingLabels, setIsGeneratingLabels] = useState(false);
  const [isSearchingBarcode, setIsSearchingBarcode] = useState(false);
  const [notice, setNotice] = useState<Notice>(null);
  // Sólo la última carga puede publicar resultados; las anteriores siguen en red.
  const latestLoad = useRef(0);
  const latestQuery = useRef<ProductQuery>({
    search: "",
    printStatus: "all",
    sort: "updated-desc",
    page: 1,
    pageSize: PRODUCT_PAGE_SIZE,
  });

  const load = useCallback(async (query?: ProductQuery) => {
    if (query) latestQuery.current = query;
    const requested = latestQuery.current;
    const requestId = ++latestLoad.current;
    setIsLoading(true);
    try {
      const loaded = await productsApi.page(requested);
      if (requestId === latestLoad.current) setPage(loaded);
    } catch (error) {
      if (requestId === latestLoad.current) {
        setNotice({
          kind: "error",
          message: errorMessage(
            error,
            "No se pudo conectar con la base de datos.",
          ),
        });
      }
    } finally {
      if (requestId === latestLoad.current) setIsLoading(false);
    }
  }, []);

  // El producto devuelto ya fue confirmado por el servidor; load sólo refresca la vista.
  const save = async (payload: ProductPayload, productId?: number) => {
    setIsSaving(true);
    setNotice(null);
    try {
      await productsApi.save(payload, productId);
      setNotice({
        kind: "success",
        message: productId ? "Producto actualizado." : "Producto agregado.",
      });
      await load();
      return true;
    } catch (error) {
      setNotice({
        kind: "error",
        message: errorMessage(error, "No se pudo guardar."),
      });
      return false;
    } finally {
      setIsSaving(false);
    }
  };

  const findByBarcode = async (
    barcode: string,
  ): Promise<Product | null | undefined> => {
    setIsSearchingBarcode(true);
    setNotice(null);
    try {
      return await productsApi.findByBarcode(barcode);
    } catch (error) {
      setNotice({
        kind: "error",
        message: errorMessage(error, "No se pudo buscar el código escaneado."),
      });
      return undefined;
    } finally {
      setIsSearchingBarcode(false);
    }
  };

  const remove = async (product: Product) => {
    const confirmed = window.confirm(
      `¿Eliminar “${product.name}”? Esta acción no se puede deshacer.`,
    );

    if (!confirmed) return false;
    try {
      await productsApi.remove(product.id);
      setNotice({ kind: "success", message: "Producto eliminado." });
      await load();
      return true;
    } catch (error) {
      setNotice({
        kind: "error",
        message: errorMessage(error, "No se pudo eliminar."),
      });
      return false;
    }
  };

  /** observed: copias de la selección (pueden estar fuera de la página visible). */
  const bulkUpdatePrice = async (
    price: string,
    selectedProducts: BulkProductRevision[],
    observed: Product[] = [],
  ) => {
    setIsSaving(true);
    setNotice(null);
    try {
      const result = await productsApi.bulkUpdatePrice(price, selectedProducts);
      setNotice({
        kind: "success",
        message: `${result.updated_count} precio${result.updated_count === 1 ? "" : "s"} modificado${result.updated_count === 1 ? "" : "s"}${result.unchanged_count ? `; ${result.unchanged_count} sin cambios` : ""}.`,
      });
      await load();
      return true;
    } catch (error) {
      if (error instanceof BulkPriceConflictError) {
        const conflictIds = new Set(error.conflicts.map((conflict) => conflict.id));
        const names = observed
          .filter((product) => conflictIds.has(product.id))
          .map((product) => `${product.name} (${product.barcode})`);
        setNotice({
          kind: "error",
          message: `${error.message}${names.length ? ` Desactualizados: ${names.join(", ")}.` : ""} Recargá y revisá la selección antes de volver a intentar.`,
        });
      } else {
        setNotice({
          kind: "error",
          message: errorMessage(error, "No se pudieron cambiar los precios."),
        });
      }
      return false;
    } finally {
      setIsSaving(false);
    }
  };

  const bulkDelete = async (productIds: number[]) => {
    setIsSaving(true);
    setNotice(null);
    try {
      const result = await productsApi.bulkDelete(productIds);
      setNotice({
        kind: "success",
        message: `${result.deleted_count} producto${result.deleted_count === 1 ? "" : "s"} eliminado${result.deleted_count === 1 ? "" : "s"}.`,
      });
      await load();
      return true;
    } catch (error) {
      setNotice({
        kind: "error",
        message: errorMessage(error, "No se pudieron eliminar los productos."),
      });
      return false;
    } finally {
      setIsSaving(false);
    }
  };

  const importProducts = async (file: File) => {
    setIsSaving(true);
    setNotice(null);
    try {
      const result = await productsApi.import(file);
      const omitted = result.skipped_barcodes.length;
      const preserved = result.preserved_price_barcodes.length;
      const invalid = result.invalid_rows.length;
      setNotice({
        kind: invalid ? "error" : "success",
        message: `Importación completa: ${result.imported_count} nuevos, ${result.updated_count} existentes, ${result.price_updated_count} precios aumentados${preserved ? ` y ${preserved} precios menores rechazados` : ""}${omitted ? `; ${omitted} omitidos por no tener código de barras` : ""}${invalid ? `; ${invalid} filas rechazadas por datos inválidos: ${result.invalid_rows.join(" | ")}` : ""}.`,
      });
      await load();
      return true;
    } catch (error) {
      setNotice({
        kind: "error",
        message: errorMessage(error, "No se pudo importar."),
      });
      return false;
    } finally {
      setIsSaving(false);
    }
  };

  const exportRegister = async () => {
    setIsExporting(true);
    setNotice(null);
    try {
      await productsApi.exportRegister();
      setNotice({
        kind: "success",
        message: "PRESUR1.DAT generado correctamente para la caja.",
      });
    } catch (error) {
      setNotice({
        kind: "error",
        message: errorMessage(error, "No se pudo generar PRESUR1.DAT."),
      });
    } finally {
      setIsExporting(false);
    }
  };

  const generateLabels = async (
    selection: LabelRequest,
  ): Promise<GeneratedLabels | null> => {
    setIsGeneratingLabels(true);
    setNotice(null);
    try {
      return await productsApi.generateLabels(selection);
    } catch (error) {
      setNotice({
        kind: "error",
        message: errorMessage(error, "No se pudieron generar los carteles."),
      });
      return null;
    } finally {
      setIsGeneratingLabels(false);
    }
  };

  const setPrintStatus = async (observedProducts: Pick<Product, "id" | "label_version">[], printed: boolean) => {
    setIsSaving(true);
    setNotice(null);
    try {
      const result = await productsApi.setPrintStatus(observedProducts, printed);
      setNotice({
        kind: "success",
        message: `${result.updated_count} cartel${result.updated_count === 1 ? "" : "es"} marcado${result.updated_count === 1 ? "" : "s"} como ${printed ? "impreso" : "pendiente"}.`,
      });
      await load();
      return true;
    } catch (error) {
      setNotice({
        kind: "error",
        message: errorMessage(error, "No se pudo cambiar el estado de impresión."),
      });
      return false;
    } finally {
      setIsSaving(false);
    }
  };

  const confirmLabelBatch = async (batchId: string) => {
    setIsSaving(true);
    setNotice(null);
    try {
      const result = await productsApi.confirmLabelBatch(batchId);
      const staleCount =
        result.stale_product_ids.length + result.missing_product_ids.length;
      setNotice({
        kind: staleCount ? "error" : "success",
        message: staleCount
          ? `${result.marked_count} carteles confirmados; ${staleCount} no se marcaron porque el producto cambió o ya no existe.`
          : `${result.marked_count} carteles marcados como impresos.`,
      });
      await load();
      return result;
    } catch (error) {
      setNotice({
        kind: "error",
        message: errorMessage(error, "No se pudo confirmar el lote impreso."),
      });
      return null;
    } finally {
      setIsSaving(false);
    }
  };

  return {
    products,
    page,
    isLoading,
    isSaving,
    isExporting,
    isGeneratingLabels,
    isSearchingBarcode,
    notice,
    setNotice,
    load,
    save,
    findByBarcode,
    remove,
    bulkUpdatePrice,
    bulkDelete,
    importProducts,
    exportRegister,
    generateLabels,
    setPrintStatus,
    confirmLabelBatch,
  };
}
