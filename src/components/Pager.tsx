/** Navegación de una lista paginada en servidor; total describe todo el conjunto. */
import { Icon } from "./Icon";

type Props = {
  page: number;
  pageSize: number;
  total: number;
  shown: number;
  onPageChange: (page: number) => void;
};

export function Pager({ page, pageSize, total, shown, onPageChange }: Props) {
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const start = shown ? (page - 1) * pageSize + 1 : 0;
  return (
    <footer className="pagination">
      <p>
        Mostrando <strong>{start}–{start ? start + shown - 1 : 0}</strong> de <strong>{total}</strong>
      </p>
      <div>
        <button type="button" disabled={page <= 1} onClick={() => onPageChange(page - 1)}>
          <Icon name="left" /> Anterior
        </button>
        <span>Página {page} de {totalPages}</span>
        <button type="button" disabled={page >= totalPages} onClick={() => onPageChange(page + 1)}>
          Siguiente <Icon name="arrow" />
        </button>
      </div>
    </footer>
  );
}
