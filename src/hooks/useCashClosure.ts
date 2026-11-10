/**
 * Estado de un cierre con control optimista. `record` es la versión del servidor
 * sobre la que se edita; `amounts` es el borrador local. Confirmar envía los
 * importes revisados y la revisión en una sola operación. Ante un conflicto se
 * conserva el borrador y sólo una decisión explícita (`resolve`) cambia la base.
 */
import { useEffect, useState } from "react";
import { closuresApi, type Closure } from "../api/cashClosures";
import { closureSummary, type Amounts } from "../utils/cashClosure";
import { revisionConflict } from "../utils/conflicts";
const empty = (): Amounts => ({ cash: ["", ""], transfers: [""], posnet: [""], orders: [""] });
export type ClosureConflict = { message: string; current: Closure; draft: Amounts };
export function useCashClosure(date: string) {
  const [record, setRecord] = useState<Closure | null>(null);
  const [amounts, setAmounts] = useState<Amounts>(empty);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [conflict, setConflict] = useState<ClosureConflict | null>(null);
  const [reload, setReload] = useState(0);
  useEffect(() => {
    let active = true;
    closuresApi.get(date).then((value) => {
      if (active) { setRecord(value); setAmounts(value.amounts); setConflict(null); setLoading(false); setError(""); }
    }).catch((reason: Error) => { if (active) { setError(reason.message); setLoading(false); } });
    return () => { active = false; };
  }, [date, reload]);
  const summary = closureSummary(amounts, record?.sales_total ?? "0.00");
  const run = async (action: "save" | "confirm" | "reopen") => {
    if (busy || !record || conflict) return;
    if (action !== "reopen" && summary.invalid.length) { setError("Corregí los importes marcados antes de guardar."); return; }
    setBusy(true); setError(""); setMessage("");
    try {
      const next = action === "reopen" ? await closuresApi.reopen(date, record.revision)
        : action === "confirm" ? await closuresApi.confirm(date, summary.normalized, record.revision)
        : await closuresApi.save(date, summary.normalized, record.revision);
      setRecord(next); setAmounts(next.amounts);
      setMessage(action === "confirm" ? "Cierre confirmado." : action === "reopen" ? "Cierre reabierto." : "Borrador guardado.");
    } catch (reason) {
      const stale = revisionConflict<Closure>(reason);
      if (stale?.current) {
        // No se toca record ni amounts: el usuario compara y decide.
        setConflict({ message: stale.message, current: stale.current, draft: summary.normalized });
        setError(`${stale.message} Tus importes se conservan; revisá las diferencias.`);
      } else setError(reason instanceof Error ? reason.message : "No se pudo guardar.");
    }
    finally { setBusy(false); }
  };
  /** current: descarta el borrador. mine: conserva el borrador sobre la revisión actual (sólo si sigue en borrador). */
  const resolve = (choice: "current" | "mine") => {
    if (!conflict) return;
    if (choice === "mine" && conflict.current.status !== "draft") return;
    setRecord(conflict.current);
    if (choice === "current") setAmounts(conflict.current.amounts);
    setConflict(null); setError("");
    setMessage(choice === "current" ? "Se cargaron los importes actuales." : "Tu borrador se mantiene sobre la versión actual. Revisalo y guardá o confirmá.");
  };
  return { record, amounts, setAmounts, loading, busy, error, message, summary, run, conflict, resolve,
    dismiss: () => { setError(""); setMessage(""); },
    refresh: () => { setLoading(true); setReload((value) => value + 1); } };
}
