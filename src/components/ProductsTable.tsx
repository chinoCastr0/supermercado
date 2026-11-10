/**
 * Representación de una página del servidor y emisión de acciones mediante callbacks.
 * No consulta la API. isSelected/canToggle vienen de la selección entre páginas
 * (utils/productSelection). Un callback ausente oculta su acción: el padre los
 * omite según los permisos.
 */
import { Skeleton } from "./Skeleton";
import { Icon } from "./Icon";
import type { Product } from "../types/product";
import { formatDate } from "../utils/formatters";
import { formatMoney } from "../utils/money";

type Props = {
  products: Product[];
  total: number;
  page: number;
  pageSize: number;
  totalPages: number;
  isLoading: boolean;
  hasActiveFilters: boolean;
  isSelected: (product: Product) => boolean;
  canToggle: (product: Product) => boolean;
  onPageChange: (page: number) => void;
  onCreate?: () => void;
  onEdit?: (product: Product) => void;
  onDelete?: (product: Product) => void;
  onToggleSelected: (product: Product) => void;
  onTogglePage: (products: Product[], selected: boolean) => void;
  onPrintStatus?: (product: Product, printed: boolean) => void;
};

/** Muestra una página y notifica selección, edición, borrado e impresión. */
export function ProductsTable({
  products,
  total,
  page,
  pageSize,
  totalPages,
  isLoading,
  hasActiveFilters,
  isSelected,
  canToggle,
  onPageChange,
  onCreate,
  onEdit,
  onDelete,
  onToggleSelected,
  onTogglePage,
  onPrintStatus,
}: Props) {
  const start = total && products.length ? (page - 1) * pageSize + 1 : 0;
  const end = start ? start + products.length - 1 : 0;
  const toggleable = products.filter(canToggle);
  const allPageSelected =
    toggleable.length > 0 && toggleable.every(isSelected);
  const hasAnyProducts = total > 0 || hasActiveFilters;

  if (isLoading)
    return (
      <Skeleton label="Cargando inventario" />
    );
  if (!products.length)
    return (
      <div className="state-panel">
        <div className="empty-icon"><Icon name="search" /></div>
        <h3>No encontramos productos</h3>
        <p>
          {hasAnyProducts
            ? "Probá cambiando la búsqueda o los filtros."
            : onCreate
              ? "Agregá tu primer producto o importá una planilla."
              : "Todavía no hay productos cargados en esta organización."}
        </p>
        {hasAnyProducts && <a className="button secondary" href="#product-search">Revisar búsqueda</a>}
        {!hasAnyProducts && onCreate && (
          <button className="button primary" type="button" onClick={onCreate}>
            <Icon name="plus" /> Nuevo producto
          </button>
        )}
      </div>
    );

  return (
    <>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th className="selection-cell">
                <input
                  type="checkbox"
                  checked={allPageSelected}
                  disabled={!toggleable.length}
                  onChange={(event) =>
                    onTogglePage(toggleable, event.target.checked)
                  }
                  aria-label="Seleccionar productos de esta página"
                />
              </th>
              <th>Producto</th>
              <th>Código de barras</th>
              <th className="numeric">Precio</th>
              <th>Última actualización</th>
              <th className="numeric">Peso</th>
              <th>Cartel</th>
              <th>
                <span className="sr-only">Acciones</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {products.map((product) => (
              <tr key={product.id}>
                <td className="selection-cell" data-label="Seleccionar">
                  <input
                    type="checkbox"
                    checked={isSelected(product)}
                    disabled={!canToggle(product)}
                    onChange={() => onToggleSelected(product)}
                    aria-label={`Seleccionar ${product.name}`}
                  />
                </td>
                <td data-label="Producto">
                  <div className="product-cell">
                    <span className="product-avatar">
                      {product.name.charAt(0).toLocaleUpperCase("es")}
                    </span>
                    <div>
                      <strong>{product.name}</strong>
                      <small>ID #{product.id}</small>
                    </div>
                  </div>
                </td>
                <td data-label="Código">
                  <code>{product.barcode}</code>
                </td>
                <td data-label="Precio">
                  <strong className="price">
                    {formatMoney(product.price)}
                  </strong>
                </td>
                <td data-label="Actualizado">
                  <time dateTime={product.last_updated}>
                    {formatDate(product.last_updated)}
                  </time>
                </td>
                <td data-label="Peso">
                  {product.weight !== null && product.weight_unit ? (
                    <strong>
                      {Number(product.weight).toLocaleString("es-AR", {
                        maximumFractionDigits: 2,
                      })}{" "}
                      {product.weight_unit}
                    </strong>
                  ) : (
                    <span className="muted-value">Sin especificar</span>
                  )}
                </td>
                <td data-label="Impreso">
                  <button
                    className={`print-status ${product.printed ? "printed" : "pending"}`}
                    type="button"
                    disabled={!onPrintStatus}
                    onClick={() => onPrintStatus?.(product, !product.printed)}
                    aria-label={
                      product.printed
                        ? `Volver a marcar ${product.name} como pendiente`
                        : `Marcar ${product.name} como impreso`
                    }
                  >
                    <i /> {product.printed ? "Impreso" : "Pendiente"}
                  </button>
                </td>
                <td className="row-actions">
                  {onEdit && (
                    <button
                      type="button"
                      onClick={() => onEdit(product)}
                      aria-label={`Editar ${product.name}`}
                    >
                      Editar
                    </button>
                  )}
                  {onDelete && (
                    <button
                      className="delete"
                      type="button"
                      onClick={() => onDelete(product)}
                      aria-label={`Eliminar ${product.name}`}
                    >
                      <Icon name="trash" />
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <footer className="pagination">
        <p>
          Mostrando{" "}
          <strong>
            {start}–{end}
          </strong>{" "}
          de <strong>{total}</strong>
        </p>
        <div>
          <button
            type="button"
            disabled={page === 1}
            onClick={() => onPageChange(page - 1)}
          >
            <Icon name="left" /> Anterior
          </button>
          <span>
            Página {page} de {totalPages}
          </span>
          <button
            type="button"
            disabled={page >= totalPages}
            onClick={() => onPageChange(page + 1)}
          >
            Siguiente <Icon name="arrow" />
          </button>
        </div>
      </footer>
    </>
  );
}
