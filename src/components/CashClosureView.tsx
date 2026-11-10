/** Formulario de arqueo y diferencia respecto de ventas del servidor. */
import { useCashClosure } from "../hooks/useCashClosure";
import { usePermissions } from "../hooks/usePermissions";
import { AmountGroup } from "./AmountGroup";
import { Skeleton } from "./Skeleton";
import { NoticeBanner } from "./NoticeBanner";
import { Icon } from "./Icon";
import { amountKeys } from "../utils/cashClosure";
import { closureConflictRows } from "../utils/conflicts";
import { formatMoney } from "../utils/money";
import { CashClosureHistory } from "./CashClosureHistory";
const labels = { cash: "Efectivo", transfers: "Transferencia", posnet: "Posnet", orders: "Pedido" };
export function CashClosureView({ date }: { date: string }) {
  const cash = useCashClosure(date);
  const { isAdmin } = usePermissions();
  if (cash.loading) return <Skeleton label="Cargando cierre" />;
  const locked = cash.record?.status === "confirmed";
  return <div className="cash-closure">
    {(cash.error || cash.message) && <NoticeBanner notice={{ kind: cash.error ? "error" : "success", message: cash.error || cash.message }} onClose={cash.dismiss} />}
    {!cash.record ? <button className="button secondary" onClick={cash.refresh}>Reintentar carga</button> : <>
      <p>{locked ? "Cierre confirmado · importes bloqueados" : "Borrador de cierre"} · <button className="button ghost" disabled={cash.busy} onClick={() => { if (window.confirm("¿Recargar el cierre y descartar los cambios sin guardar?")) cash.refresh(); }}>Recargar</button></p>
      {cash.conflict && <div className="conflict-panel" role="alert">
        <p><strong>{cash.conflict.message}</strong> No se guardó ni confirmó nada. Tus importes siguen en pantalla.</p>
        <p>Estado actual: {cash.conflict.current.status === "confirmed" ? "confirmado" : "borrador"} · total {formatMoney(cash.conflict.current.total)}</p>
        <table><thead><tr><th>Grupo</th><th>Tu borrador</th><th>Actual</th></tr></thead><tbody>
          {closureConflictRows(cash.conflict.draft, cash.conflict.current.amounts).map(row => <tr key={row.key}>
            <td>{row.label}{row.differs ? " · distinto" : ""}</td><td>{formatMoney(row.mine)}</td><td>{formatMoney(row.current)}</td></tr>)}
        </tbody></table>
        <div className="conflict-actions">
          <button className="button secondary" onClick={() => cash.resolve("current")}>Descartar mis importes y cargar los actuales</button>
          {cash.conflict.current.status === "draft"
            ? <button className="button secondary" onClick={() => cash.resolve("mine")}>Mantener mis importes sobre la versión actual</button>
            : <p>El cierre ya está confirmado: un administrador debe reabrirlo antes de cambiarlo.</p>}
        </div>
      </div>}
      <div className="closure-groups">{amountKeys.map((key) => <AmountGroup key={key} label={labels[key]} addLabel={`Agregar ${labels[key].toLowerCase()}`} items={cash.amounts[key]}
        fixed={key === "cash"} disabled={locked || cash.busy} subtotal={cash.summary.subtotals[key]}
        invalid={cash.amounts[key].map((_, index) => cash.summary.invalid.includes(`${key}-${index}`))}
        onChange={(items) => cash.setAmounts({ ...cash.amounts, [key]: items })} />)}</div>
      <div className="data-card closure-summary">
        <h2>Total de caja: {formatMoney(cash.summary.total)}</h2>
        <p>Total de ventas del sistema: {formatMoney(cash.record.sales_total)}</p>
        <p className={cash.summary.direction === "short" ? "cash-short" : cash.summary.direction === "over" ? "cash-enough" : ""}>
          <Icon name={cash.summary.direction === "balanced" ? "check" : "alert"} /> {cash.summary.direction === "balanced" ? "Cuadra" : `${cash.summary.direction === "short" ? "Faltan" : "Sobran"} ${formatMoney(cash.summary.difference)}`}
        </p>
        {cash.summary.invalid.length > 0 && <p>Los importes inválidos no se incluyen en los totales.</p>}
        {locked ? isAdmin && <button className="button secondary" disabled={cash.busy || Boolean(cash.conflict)} onClick={() => void cash.run("reopen")}>Reabrir cierre</button> : <div className="cash-actions">
          <button className="button secondary" disabled={cash.busy || Boolean(cash.conflict)} onClick={() => void cash.run("save")}>Guardar borrador</button>
          <button className="button primary" disabled={cash.busy || Boolean(cash.conflict)} onClick={() => { if (window.confirm(`¿Confirmar y bloquear el cierre con total de caja ${formatMoney(cash.summary.total)}?`)) void cash.run("confirm"); }}>Confirmar cierre</button>
        </div>}
      </div>
      <CashClosureHistory key={`${date}:${cash.record.revision}`} date={date} />
    </>}
  </div>;
}
