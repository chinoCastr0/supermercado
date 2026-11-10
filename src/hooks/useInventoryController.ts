/** Coordinación del inventario: consultas, selección, edición, lector y carteles.
 * App mantiene este hook montado entre vistas para conservar borradores y selección.
 */
import { useEffect, useRef, useState } from "react";
import type { AppView } from "../components/Layout";
import type { ScannerLookupOutcome } from "../components/BarcodeScanner";
import type { LabelPreview } from "../components/LabelPreviewModal";
import { PRODUCT_PAGE_SIZE, useProducts } from "./useProducts";
import { usePermissions } from "./usePermissions";
import { useBarcodeKeyboard } from "./useBarcodeKeyboard";
import type { PrintFilter, Product, ProductListFilters, ProductSort, ProductPayload } from "../types/product";
import { closeProductEditor, saveProductAndReset } from "../utils/productModal";
import { emptySelection, explicitProducts, labelRequest, selectAllPending as selectAllPendingOf,
  selectionCount, syncWithFilters, toggleMany, toggleProduct, withoutIds, type ProductSelection } from "../utils/productSelection";
import { canOpenProduct } from "../utils/permissions";
import { scheduleDebouncedSearch } from "../utils/productSearch";

export function useInventoryController(view: AppView) {
  const inventory = useProducts();
  const can = usePermissions();
  const loadProducts = inventory.load;
  const [query, storeQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [printStatus, storePrintStatus] = useState<PrintFilter>("all");
  const [sort, setSort] = useState<ProductSort>("updated-desc");
  const [page, setPage] = useState(1);
  const [modal, setModal] = useState<
    "product" | "import" | "scanner" | null
  >(null);
  const [editing, setEditing] = useState<Product | null>(null);
  const [newProductBarcode, setNewProductBarcode] = useState("");
  const [focusProductCost, setFocusProductCost] = useState(false);
  const searchInputRef = useRef<HTMLInputElement>(null);
  const restoreSearchFocus = useRef(false);
  const [storedSelection, setSelection] = useState<ProductSelection>(emptySelection);
  const [bulkPriceProducts, setBulkPriceProducts] = useState<Product[] | null>(
    null,
  );
  const [labelPreview, setLabelPreview] = useState<LabelPreview | null>(null);
  const discardFilterSelection = () =>
    setSelection((current) => current.mode === "filter" ? emptySelection : current);
  const setQuery = (value: string) => {
    if (value !== query) discardFilterSelection();
    storeQuery(value);
  };
  const setPrintStatus = (value: PrintFilter) => {
    if (value !== printStatus) discardFilterSelection();
    storePrintStatus(value);
  };


  useEffect(() => {
    if (modal === null && restoreSearchFocus.current) {
      restoreSearchFocus.current = false;
      searchInputRef.current?.focus({ preventScroll: true });
    }
  }, [modal]);

  useEffect(
    () => scheduleDebouncedSearch(query, setDebouncedQuery),
    [query],
  );

  const filters: ProductListFilters = { search: debouncedQuery, printStatus };
  // Filtro, orden y paginación se resuelven en SQL; summary describe todo el filtro.
  const summary = inventory.page.summary;
  const totalPages = Math.max(1, Math.ceil(inventory.page.total / PRODUCT_PAGE_SIZE));
  // Tras borrar o filtrar, una página posterior al final pide la última.
  const currentPage = Math.min(page, totalPages);
  useEffect(() => {
    void loadProducts({
      search: debouncedQuery, printStatus, sort, page: currentPage, pageSize: PRODUCT_PAGE_SIZE,
    });
  }, [debouncedQuery, loadProducts, printStatus, sort, currentPage]);
  const visible = inventory.products;
  // La selección por filtro pertenece al filtro con que se creó.
  const selection = syncWithFilters(storedSelection, filters);
  if (selection !== storedSelection) setSelection(selection);
  const updateSelection = (change: (current: ProductSelection) => ProductSelection) =>
    setSelection((current) => change(syncWithFilters(current, filters)));
  const resetPage =
    <T,>(setter: (value: T) => void) =>
    (value: T) => {
      setter(value);
      setPage(1);
    };
  const closeModal = () => setModal(null);
  const closeProductModal = () => closeProductEditor({
    setNewProductBarcode, setFocusProductCost, restoreSearchFocus, closeModal,
  });
  const saveProduct = (payload: ProductPayload, productId?: number) =>
    saveProductAndReset(inventory.save, payload, productId, () => {
      setQuery("");
      setDebouncedQuery("");
      setPage(1);
    });
  const createProduct = () => {
    setFocusProductCost(false);
    setEditing(null);
    setNewProductBarcode("");
    setModal("product");
  };
  const editProduct = (product: Product) => {
    setFocusProductCost(false);
    setEditing(product);
    setNewProductBarcode("");
    setModal("product");
  };
  const handleScannedBarcode = async (
    barcode: string,
  ): Promise<ScannerLookupOutcome> => {
    const product = await inventory.findByBarcode(barcode);
    if (product === undefined) return "error";
    if (product === null) {
      if (can.canManageProducts) createScannedProduct(barcode);
      else
        inventory.setNotice({
          kind: "error",
          message: `No existe un producto con el código ${barcode} y tu rol no permite darlo de alta.`,
        });
      return "not-found";
    }
    if (!canOpenProduct(can)) {
      inventory.setNotice({
        kind: "success",
        message: `${product.name}: ${product.barcode}`,
      });
      return "found";
    }
    editProduct(product);
    setFocusProductCost(true);
    return "found";
  };
  const createScannedProduct = (barcode: string) => {
    setFocusProductCost(false);
    setEditing(null);
    setNewProductBarcode(barcode);
    setModal("product");
  };
  useBarcodeKeyboard(
    view === "productos" &&
      modal === null &&
      bulkPriceProducts === null &&
      labelPreview === null,
    handleScannedBarcode,
  );
  // Selección entre páginas: copias observadas (manual) o «todos los pendientes» (filtro).
  const selectedProducts = explicitProducts(selection);
  const selectedCount = selectionCount(selection);
  const manualSelection = selection.mode === "ids" && selectedCount > 0;
  const toggleSelected = (product: Product) =>
    updateSelection((current) => toggleProduct(current, product));
  const togglePage = (products: Product[], selected: boolean) =>
    updateSelection((current) => toggleMany(current, products, selected));
  const selectAllPending = () => {
    if (
      manualSelection &&
      !window.confirm(
        `Reemplazar los ${selectedCount} productos marcados por todos los pendientes del filtro (${summary.pending})?`,
      )
    )
      return;
    setSelection(selectAllPendingOf(filters, summary.pending));
  };
  const generateLabels = async () => {
    if (!selectedCount && !summary.pending) {
      inventory.setNotice({
        kind: "error",
        message: "Seleccioná productos o filtrá carteles pendientes.",
      });
      return;
    }
    const generated = await inventory.generateLabels(labelRequest(selection, filters, sort));
    if (!generated) return;
    setLabelPreview({
      ...generated,
      url: URL.createObjectURL(generated.blob),
    });
  };
  const closeLabelPreview = () => {
    if (labelPreview) URL.revokeObjectURL(labelPreview.url);
    setLabelPreview(null);
  };
  const confirmLabelBatch = async () => {
    if (!labelPreview) return;
    const confirmed = window.confirm(
      `¿Confirmás que se imprimieron ${labelPreview.productCount} carteles?`,
    );
    if (!confirmed) return;
    const result = await inventory.confirmLabelBatch(labelPreview.batchId);
    if (result) {
      // El servidor identifica exactamente las versiones confirmadas del lote.
      updateSelection((current) => withoutIds(current, result.confirmed_product_ids));
      closeLabelPreview();
    }
  };
  const markSelection = async (printed: boolean) => {
    if (!selectedProducts.length) return;
    const label = printed ? "impresos" : "pendientes";
    if (
      !window.confirm(
        `¿Marcar ${selectedProducts.length} producto${selectedProducts.length === 1 ? "" : "s"} como ${label}?`,
      )
    )
      return;
    if (await inventory.setPrintStatus(selectedProducts, printed)) {
      setSelection(emptySelection);
    }
  };
  const deleteProduct = async (product: Product) => {
    if (!(await inventory.remove(product))) return;
    updateSelection((current) =>
      current.mode === "ids" ? withoutIds(current, [product.id]) : current,
    );
  };
  // La copia conserva las revisiones que el usuario revisará antes de confirmar.
  const openBulkPrice = () => {
    setBulkPriceProducts(
      selectedProducts.map((product) => ({ ...product })),
    );
  };
  const applyBulkPrice = async (
    price: string,
    products: { id: number; expected_revision: number }[],
  ) => {
    const applied = await inventory.bulkUpdatePrice(price, products, bulkPriceProducts ?? []);
    if (applied) {
      setSelection(emptySelection);
      setBulkPriceProducts(null);
    }
    return applied;
  };
  const deleteSelected = async () => {
    if (!selectedProducts.length) return;
    const confirmed = window.confirm(
      `¿Eliminar permanentemente ${selectedProducts.length} producto${selectedProducts.length === 1 ? "" : "s"}?`,
    );
    if (!confirmed) return;
    if (await inventory.bulkDelete(selectedProducts.map((product) => product.id))) {
      setSelection(emptySelection);
    }
  };

  return {
    inventory, can, query, setQuery, debouncedQuery,
    printStatus, setPrintStatus, sort, setSort, setPage,
    modal, setModal, editing, newProductBarcode, focusProductCost,
    searchInputRef, selection, setSelection, bulkPriceProducts, setBulkPriceProducts,
    labelPreview, summary, totalPages, currentPage, visible,
    resetPage, closeModal, closeProductModal, saveProduct, createProduct,
    editProduct, handleScannedBarcode, selectedCount, manualSelection, toggleSelected,
    togglePage, selectAllPending, generateLabels, closeLabelPreview, confirmLabelBatch,
    markSelection, deleteProduct, openBulkPrice, applyBulkPrice, deleteSelected,
  };
}
