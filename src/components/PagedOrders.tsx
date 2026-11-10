/** Lista de pedidos paginada en servidor (anulados o detalle de un informe). */
import { useEffect, useState } from "react";
import type { Order, Paged } from "../types/order";
import { OrderCards } from "./OrderCards";
import { Pager } from "./Pager";

type Props = {
  load: (page: number) => Promise<Paged<Order>>;
  actions?: (order: Order) => React.ReactNode;
};

export function PagedOrders({ load, actions }: Props) {
  const [page, setPage] = useState(1);
  const [result, setResult] = useState<{ page: number; data: Paged<Order> } | null>(null);
  const [error, setError] = useState<{ page: number; message: string } | null>(null);
  useEffect(() => {
    let active = true;
    load(page)
      .then(data => { if (active) setResult({ page, data }); })
      .catch(reason => { if (active) setError({ page, message: reason instanceof Error ? reason.message : "No se pudieron cargar los pedidos" }); });
    return () => { active = false; };
    // load cambia en cada render del padre; la clave del componente define el conjunto.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [page]);
  if (error?.page === page) return <p role="alert" className="notice error">{error.message}</p>;
  if (result?.page !== page) return <p role="status">Cargando pedidos…</p>;
  return <>
    <OrderCards orders={result.data.items} actions={actions} />
    {result.data.total > result.data.page_size && <Pager page={page} pageSize={result.data.page_size} total={result.data.total} shown={result.data.items.length} onPageChange={setPage} />}
  </>;
}
