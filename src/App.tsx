/**
 * Composición de vistas y modales. useInventoryController coordina el inventario.
 * El hook administra operaciones remotas. Filtro, orden y paginación ocurren en
 * el servidor: sólo se descarga la página visible y sus indicadores.
 * La selección entre páginas está definida en utils/productSelection.
 * Los botones se ocultan según los permisos de Clerk de la organización activa;
 * el backend vuelve a exigirlos y un 403 se muestra en NoticeBanner.
 */
import { Skeleton } from "./components/Skeleton";
import { useAuth } from "@clerk/react";
import { CashView } from "./components/CashView";
import { Icon } from "./components/Icon";
import { lazy, Suspense, useState } from "react";
import "./App.css";
import { BulkPriceModal } from "./components/BulkPriceModal";
import { ImportModal } from "./components/ImportModal";
import { LabelPreviewModal } from "./components/LabelPreviewModal";
import { Layout, type AppView } from "./components/Layout";
import { MissingProductsView } from "./components/MissingProductsView";
import { Modal } from "./components/Modal";
import { NoticeBanner } from "./components/NoticeBanner";
import { ProductFilters } from "./components/ProductFilters";
import { ProductModal } from "./components/ProductModal";
import { ProductsTable } from "./components/ProductsTable";
import { StatsCards } from "./components/StatsCards";
import { TeamView } from "./components/TeamView";
import { OrdersView } from "./components/OrdersView";
import { PRODUCT_PAGE_SIZE } from "./hooks/useProducts";
import { useInventoryController } from "./hooks/useInventoryController";
import { canToggle, emptySelection, isSelected } from "./utils/productSelection";
import { canOpenProduct, productFormAccess } from "./utils/permissions";
import { applySearchInput } from "./utils/productSearch";

const BarcodeScanner = lazy(() =>
  import("./components/BarcodeScanner").then(({ BarcodeScanner }) => ({
    default: BarcodeScanner,
  })),
);

/** Compone las vistas manteniendo el estado del inventario entre navegaciones. */
function App() {
  const { userId, orgId } = useAuth();
  const [view, setView] = useState<AppView>("productos");
  const {
    inventory, can, query, setQuery, debouncedQuery,
    printStatus, setPrintStatus, sort, setSort, setPage,
    modal, setModal, editing, newProductBarcode, focusProductCost,
    searchInputRef, selection, setSelection, bulkPriceProducts, setBulkPriceProducts,
    labelPreview, summary, totalPages, currentPage, visible,
    resetPage, closeModal, closeProductModal, saveProduct, createProduct,
    editProduct, handleScannedBarcode, selectedCount, manualSelection, toggleSelected,
    togglePage, selectAllPending, generateLabels, closeLabelPreview, confirmLabelBatch,
    markSelection, deleteProduct, openBulkPrice, applyBulkPrice, deleteSelected,
  } = useInventoryController(view);

  return (
    <Layout
      view={view}
      onNavigate={setView}
      onImport={() => {
        if (can.canManageProducts) setModal("import");
      }}
      onRefresh={() => {
        if (view === "productos") void inventory.load();
      }}
    >
      {view === "caja" && (can.canReadProducts || can.canCreateSales) && userId && orgId && <CashView key={`${userId}:${orgId}`} storageKey={`cash-register:v1:${userId}:${orgId}`} />}
      {view === "faltantes" && <MissingProductsView canManage={can.canManageMissing} />}
      {view === "pedidos" && can.canReadOrders && userId && orgId && <OrdersView key={`${userId}:${orgId}`} storageKey={`order-create:v1:${userId}:${orgId}`} />}
      {view === "equipo" && can.isAdmin && <TeamView />}
      {view === "productos" && (
      <section className="content">
        <div className="page-heading">
          <div>
            <h1>Productos</h1>
            <p>Consultá y administrá todo tu inventario desde un solo lugar.</p>
          </div>
          <div className="heading-actions">
            <button
              className="button secondary scan-button"
              type="button"
              onClick={() => setModal("scanner")}
            >
              <Icon name="scan" /> <span>Escanear</span>
            </button>
            {can.canExportRegister && (
              <button
                className="button secondary"
                type="button"
                aria-busy={inventory.isExporting} disabled={inventory.isExporting}
                onClick={() => void inventory.exportRegister()}
              >
                {inventory.isExporting ? "Generando…" : "Exportar caja"}
              </button>
            )}
            {can.canManageProducts && (
              <>
                <button
                  className="button secondary"
                  type="button"
                  onClick={() => setModal("import")}
                >
                  <Icon name="upload" /> <span>Importar</span>
                </button>
                <button
                  className="button primary"
                  type="button"
                  onClick={createProduct}
                >
                  <Icon name="plus" /> <span>Nuevo producto</span>
                </button>
              </>
            )}
          </div>
        </div>
        {inventory.notice && (
          <NoticeBanner
            notice={inventory.notice}
            onClose={() => inventory.setNotice(null)}
          />
        )}
        {inventory.isLoading ? <Skeleton label="Cargando indicadores" rows={1} /> : <StatsCards summary={summary} />}
        <section className="data-card" aria-labelledby="table-title">
          <div className="print-toolbar">
            <div>
              <strong>
                {selection.mode === "filter"
                  ? `Todos los pendientes del filtro: ${selectedCount}`
                  : `${selectedCount} seleccionados`}
              </strong>
              <span>
                {selection.mode === "filter"
                  ? "Sólo para generar carteles; el servidor resuelve la lista al generar."
                  : `${summary.pending} pendientes en los resultados actuales`}
              </span>
            </div>
            <div>
              {selectedCount > 0 && (
                <>
                  {manualSelection && can.canEditPrices && (
                    <button
                      className="button secondary"
                      type="button"
                      aria-busy={inventory.isSaving} disabled={inventory.isSaving}
                      onClick={openBulkPrice}
                    >
                      Cambiar precio
                    </button>
                  )}
                  {manualSelection && can.canManageProducts && (
                    <button
                      className="button danger"
                      type="button"
                      aria-busy={inventory.isSaving} disabled={inventory.isSaving}
                      onClick={() => void deleteSelected()}
                    >
                      Eliminar seleccionados
                    </button>
                  )}
                  <button
                    className="button secondary"
                    type="button"
                    aria-busy={inventory.isSaving} disabled={inventory.isSaving}
                    onClick={() => setSelection(emptySelection)}
                  >
                    Limpiar selección
                  </button>
                </>
              )}
              {can.canPrintLabels && (
                <>
                  <button
                    className="button secondary"
                    type="button"
                    disabled={!summary.pending || selection.mode === "filter"}
                    onClick={selectAllPending}
                  >
                    Seleccionar todos los pendientes
                  </button>
                  <button
                    className="button secondary"
                    type="button"
                    aria-busy={inventory.isSaving} disabled={!manualSelection || inventory.isSaving}
                    onClick={() => void markSelection(false)}
                  >
                    Volver a pendientes
                  </button>
                  <button
                    className="button secondary"
                    type="button"
                    aria-busy={inventory.isSaving} disabled={!manualSelection || inventory.isSaving}
                    onClick={() => void markSelection(true)}
                  >
                    Marcar impresos
                  </button>
                  <button
                    className="button primary"
                    type="button"
                    aria-busy={inventory.isGeneratingLabels} disabled={
                      inventory.isGeneratingLabels ||
                      (!selectedCount && !summary.pending)
                    }
                    onClick={() => void generateLabels()}
                  >
                    {inventory.isGeneratingLabels
                      ? "Generando…"
                      : "Generar carteles"}
                  </button>
                </>
              )}
            </div>
          </div>
          <div className="table-toolbar">
            <div>
              <h2 id="table-title">Base de productos</h2>
              <p>
                {inventory.page.total} resultado{inventory.page.total === 1 ? "" : "s"}
              </p>
            </div>
            <ProductFilters
              searchInputRef={searchInputRef}
              query={query}
              printStatus={printStatus}
              sort={sort}
              onQueryChange={(value) =>
                applySearchInput(value, setQuery, setPage)
              }
              onPrintStatusChange={resetPage(setPrintStatus)}
              onSortChange={resetPage(setSort)}
            />
          </div>
          <ProductsTable
            products={visible}
            total={inventory.page.total}
            page={currentPage}
            pageSize={PRODUCT_PAGE_SIZE}
            totalPages={totalPages}
            isLoading={inventory.isLoading}
            hasActiveFilters={Boolean(debouncedQuery.trim()) || printStatus !== "all"}
            isSelected={(product) => isSelected(selection, product)}
            canToggle={(product) => canToggle(selection, product)}
            onPageChange={setPage}
            onCreate={can.canManageProducts ? createProduct : undefined}
            onEdit={canOpenProduct(can) ? editProduct : undefined}
            onDelete={
              can.canManageProducts
                ? (product) => void deleteProduct(product)
                : undefined
            }
            onToggleSelected={toggleSelected}
            onTogglePage={togglePage}
            onPrintStatus={
              can.canPrintLabels
                ? (product, printed) =>
                    void inventory.setPrintStatus([product], printed)
                : undefined
            }
          />
        </section>
      </section>
      )}
      {modal === "product" && (
        <ProductModal
          key={editing?.id ?? `new-${newProductBarcode || "blank"}`}
          product={editing}
          initialBarcode={newProductBarcode}
          focusCost={focusProductCost}
          access={productFormAccess(can, editing === null)}
          isSaving={inventory.isSaving}
          onClose={closeProductModal}
          onSave={saveProduct}
        />
      )}
      {modal === "import" && (
        <ImportModal
          error={
            inventory.notice?.kind === "error"
              ? inventory.notice.message
              : null
          }
          isSaving={inventory.isSaving}
          onClose={closeModal}
          onImport={inventory.importProducts}
        />
      )}
      {modal === "scanner" && (
        <Suspense
          fallback={
            <Modal
              titleId="barcode-scanner-loading-title"
              isBusy={false}
              onClose={closeModal}
              className="barcode-scanner-modal"
            >
              <div className="modal-header scanner-header">
                <h2 id="barcode-scanner-loading-title">Escanear código</h2>
                <button type="button" onClick={closeModal} aria-label="Cerrar">
          <Icon name="close" />
        </button>
              </div>
              <Skeleton label="Preparando el lector" rows={3} />
            </Modal>
          }
        >
          <BarcodeScanner
            onClose={closeModal}
            onDetected={handleScannedBarcode}
          />
        </Suspense>
      )}
      {bulkPriceProducts && (
        <BulkPriceModal
          products={bulkPriceProducts}
          isSaving={inventory.isSaving}
          error={
            inventory.notice?.kind === "error"
              ? inventory.notice.message
              : null
          }
          onClose={() => setBulkPriceProducts(null)}
          onConfirm={applyBulkPrice}
        />
      )}
      {labelPreview && (
        <LabelPreviewModal
          preview={labelPreview}
          isSaving={inventory.isSaving}
          onClose={closeLabelPreview}
          onConfirm={() => void confirmLabelBatch()}
        />
      )}
    </Layout>
  );
}

export default App;
