import { useEffect, useRef, useState, type ReactNode } from "react";
import { useOutOfView } from "../hooks/useOutOfView";
import { Icon } from "./Icon";

type Props = { children: ReactNode; canManage: boolean; modalOpen: boolean; onScan: () => void; onCreate: () => void };

export function ProductActions({ children, canManage, modalOpen, onScan, onCreate }: Props) {
  const { ref, above } = useOutOfView();
  // Ocultar las acciones con modales evita competir con su foco y sus controles.
  const visible = above && !modalOpen;
  return <>
    <div ref={ref} className="heading-actions product-heading-actions" data-manage={canManage}>{children}</div>
    <QuickActions visible={visible} canManage={canManage} onScan={onScan} onCreate={onCreate} />
  </>;
}

function QuickActions({ visible, canManage, onScan, onCreate }: Omit<Props, "children" | "modalOpen"> & { visible: boolean }) {
  const [open, setOpen] = useState(false);
  const [lastVisible, setLastVisible] = useState(visible);
  if (visible !== lastVisible) { setLastVisible(visible); setOpen(false); }
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = () => { setOpen(false); trigger.current?.focus(); };
    const key = (event: KeyboardEvent) => { if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); close(); } };
    const click = (event: MouseEvent) => { if (event.target instanceof Node && !root.current?.contains(event.target)) close(); };
    document.addEventListener("keydown", key, true);
    document.addEventListener("click", click);
    return () => { document.removeEventListener("keydown", key, true); document.removeEventListener("click", click); };
  }, [open]);
  return <div ref={root} className="product-quick-actions" data-visible={visible} inert={!visible}>
    <div id="product-quick-menu" className="product-quick-menu" data-open={open} inert={!open}>
      <button className="button" onClick={() => { setOpen(false); onScan(); }}><Icon name="scan" />Escanear</button>
      {canManage && <button className="button" onClick={() => { setOpen(false); onCreate(); }}><Icon name="plus" />Nuevo producto</button>}
    </div>
    <button ref={trigger} className="product-fab" aria-label="Acciones rápidas" aria-expanded={open} aria-controls="product-quick-menu"
      onClick={() => canManage ? setOpen(value => !value) : onScan()}><Icon name={canManage ? "plus" : "scan"} /></button>
  </div>;
}
