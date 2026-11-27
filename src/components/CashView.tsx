/** Subsecciones de Caja y fecha inicial informada por el servidor. */
import { useEffect, useRef, useState, type ReactNode } from "react";
import { usePermissions } from "../hooks/usePermissions";
import { salesApi } from "../api/sales";
import { CashRegisterView } from "./CashRegisterView";
import { SalesHistory } from "./SalesHistory";
import { CashClosureView } from "./CashClosureView";
import { Icon } from "./Icon";
import { Skeleton } from "./Skeleton";
export function CashView({ storageKey }: { storageKey: string }) {
  const navigationRef = useRef<HTMLDivElement>(null);
  const toggleRef = useRef<HTMLButtonElement>(null);
  const permissions = usePermissions();
  const [tabsOpen, setTabsOpen] = useState(false);
  const [tab, setTab] = useState("sale");
  const [date, setDate] = useState("");
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    if (!permissions.canReadSales) return;
    let active = true;
    salesApi.list().then((result) => { if (active) { setDate(result.date); setError(""); } }).catch((reason: Error) => { if (active) setError(reason.message); });
    return () => { active = false; };
  }, [permissions.canReadSales, revision]);
  useEffect(() => {
    if (!tabsOpen) return;
    const close = () => { setTabsOpen(false); toggleRef.current?.focus(); };
    const keydown = (event: KeyboardEvent) => {
      if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); close(); }
    };
    const click = (event: MouseEvent) => {
      if (event.target instanceof Node && !navigationRef.current?.contains(event.target)) close();
    };
    document.addEventListener("keydown", keydown, true);
    document.addEventListener("click", click);
    return () => { document.removeEventListener("keydown", keydown, true); document.removeEventListener("click", click); };
  }, [tabsOpen]);
  const navigation = (actions?: ReactNode) => <div ref={navigationRef} className="cash-navigation">
    <h1>Caja</h1><button ref={toggleRef} className="cash-title-toggle" type="button" aria-expanded={tabsOpen} aria-controls="cash-tabs" onClick={() => setTabsOpen(open => !open)} aria-label="Secciones de Caja"><Icon name={tabsOpen ? "close" : "list"} /></button><span className="cash-nav-divider" aria-hidden="true" />
    <nav id="cash-tabs" className="cash-tabs" aria-label="Secciones de Caja" data-open={tabsOpen} inert={!tabsOpen} onClick={() => setTabsOpen(false)}>
      <button className={`button ${tab === "sale" ? "primary" : "ghost"}`} aria-current={tab === "sale" ? "page" : undefined} onClick={() => setTab("sale")}>Cobrar</button>
      {permissions.canReadSales && <button className={`button ${tab === "history" ? "primary" : "ghost"}`} aria-current={tab === "history" ? "page" : undefined} onClick={() => setTab("history")}>Historial</button>}
      {permissions.canManageClosures && <button className={`button ${tab === "closure" ? "primary" : "ghost"}`} aria-current={tab === "closure" ? "page" : undefined} onClick={() => setTab("closure")}>Cierre</button>}
    </nav>
    {actions && <div className="cash-bar-actions">{actions}</div>}
  </div>;
  return <>
    {tab === "sale" ? <CashRegisterView storageKey={storageKey} navigation={navigation} /> : <section className="content">
      {navigation()}<div className="page-heading"><h2>{tab === "history" ? "Historial" : "Cierre de caja"}</h2><label>Fecha<input type="date" value={date} onChange={(event) => setDate(event.target.value)} /></label></div>
      {!date ? error ? <p role="alert">{error} <button className="button secondary" onClick={() => setRevision((value) => value + 1)}>Reintentar</button></p> : <Skeleton label="Consultando fecha del servidor" /> :
        tab === "history" ? <SalesHistory key={date} date={date} /> : <CashClosureView key={date} date={date} />}
    </section>}
  </>;
}
