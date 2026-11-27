/**
 * Navegación y estructura persistente que envuelve el contenido mediante children.
 * El pie del sidebar reúne sesión, tema y organización; cada vista aporta su título.
 * La navegación entre secciones es local (sin router): el padre controla `view`.
 * OrganizationSwitcher cambia la organización activa; AuthGate remonta la app.
 */
import { Icon } from "./Icon";
import { ThemeToggle } from "./ThemeToggle";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { OrganizationSwitcher, UserButton } from "@clerk/react";
import { usePermissions } from "../hooks/usePermissions";

export type AppView = "productos" | "faltantes" | "equipo" | "caja" | "pedidos";

type Props = {
  children: ReactNode;
  view: AppView;
  onNavigate: (view: AppView) => void;
  onRefresh: () => void;
};

/** Compone navegación, pie de sesión y contenido de la pantalla. */
export function Layout({
  children,
  view,
  onNavigate,
  onRefresh,
}: Props) {
  const { canReadProducts, canCreateSales, canReadOrders, isAdmin } = usePermissions();
  const [settingsOpen, setSettingsOpen] = useState(false);
  const settingsButton = useRef<HTMLButtonElement>(null);
  const settingsPanel = useRef<HTMLDivElement>(null);
  const closeSettings = () => {
    setSettingsOpen(false);
    settingsButton.current?.focus();
  };
  useEffect(() => {
    if (!settingsOpen) return;
    settingsPanel.current?.querySelector<HTMLButtonElement>("button")?.focus();
    const onOutsideClick = (event: MouseEvent) => {
      if (event.target instanceof Node && !settingsPanel.current?.contains(event.target)
          && !settingsButton.current?.contains(event.target)) closeSettings();
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") { event.preventDefault(); closeSettings(); }
    };
    document.addEventListener("click", onOutsideClick);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("click", onOutsideClick);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [settingsOpen]);
  return (
    <div className="app-shell">
      <a className="skip-link" href="#contenido">Saltar al contenido</a>
      <aside className="sidebar">
        <div className="sidebar-brand"><img className="brand-mark" src="/favicon-32x32.png" srcSet="/favicon-64x64.png 2x" width={32} height={32} alt="" /><span>Inventario</span></div>
        <p className="nav-caption">Espacio de trabajo</p>
        <nav aria-label="Navegación principal">
          {canReadOrders && <button className={`nav-item ${view === "pedidos" ? "active" : ""}`} type="button" aria-current={view === "pedidos" ? "page" : undefined} onClick={() => onNavigate("pedidos")}><span><Icon name="list" /></span> Pedidos</button>}
          {(canReadProducts || canCreateSales) && <button
            className={`nav-item ${view === "caja" ? "active" : ""}`}
            type="button" aria-current={view === "caja" ? "page" : undefined}
            onClick={() => onNavigate("caja")}
          ><span><Icon name="scan" /></span> Caja</button>}
          <button
            className={`nav-item ${view === "productos" ? "active" : ""}`}
            type="button"
            aria-current={view === "productos" ? "page" : undefined}
            onClick={() => onNavigate("productos")}
          >
            <span><Icon name="box" /></span> Productos
          </button>
          <button
            className={`nav-item ${view === "faltantes" ? "active" : ""}`}
            type="button"
            aria-current={view === "faltantes" ? "page" : undefined}
            onClick={() => onNavigate("faltantes")}
          >
            <span><Icon name="list" /></span> Faltantes
          </button>
          {isAdmin && (
            <button
              className={`nav-item ${view === "equipo" ? "active" : ""}`}
              type="button"
              aria-current={view === "equipo" ? "page" : undefined}
              onClick={() => onNavigate("equipo")}
            >
              <span><Icon name="users" /></span> Equipo
            </button>
          )}
        </nav>
        <div className="sidebar-foot">
          <UserButton showName appearance={{ elements: {
            rootBox: { minWidth: 0, flex: 1 },
            userButtonTrigger: { minHeight: "44px", minWidth: "44px", maxWidth: "100%" },
            userButtonBox: { flexDirection: "row-reverse", minWidth: 0 },
            userButtonOuterIdentifier: { overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", color: "var(--ink)" },
          } }} />
          <button ref={settingsButton} className="icon-button" type="button"
            aria-label="Configuración" aria-expanded={settingsOpen} aria-controls="sidebar-settings"
            onClick={() => settingsOpen ? closeSettings() : setSettingsOpen(true)}>
            <Icon name="settings" />
          </button>
          <div ref={settingsPanel} id="sidebar-settings" className="sidebar-settings"
            role="region" aria-label="Configuración del espacio" hidden={!settingsOpen} onChange={closeSettings}>
            <div className="settings-theme" onClick={closeSettings}><span>Tema</span><ThemeToggle /></div>
            {/* Invitar, cambiar roles y quitar miembros aparecen dentro del
                perfil de la organización sólo con org:sys_memberships:manage
                (admin); el resto ve la lista de miembros en modo lectura. */}
            <OrganizationSwitcher hidePersonal appearance={{ elements: {
              rootBox: { width: "100%", minWidth: 0 },
              organizationSwitcherTrigger: { width: "100%", maxWidth: "100%", minWidth: 0, minHeight: "44px" },
              organizationPreview: { minWidth: 0, flex: 1 },
              organizationPreviewTextContainer: { minWidth: 0, flex: 1 },
              organizationPreviewMainIdentifier: { display: "block", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" },
            } }} />

            {view === "productos" && <button className="button" type="button" onClick={() => { onRefresh(); closeSettings(); }}>
              <Icon name="refresh" /> Actualizar
            </button>}
          </div>
        </div>
      </aside>
      <main className="main-content" id="productos">
        <div id="contenido" tabIndex={-1}>{children}</div>
      </main>
    </div>
  );
}
