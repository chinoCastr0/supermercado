/** Las preferencias cambian atributos sin remontar formularios ni la sesión. */
import { useEffect, useId, useRef, useState } from "react";
import { applyPreference, identities, themes, validIdentity, validTheme } from "../utils/appearance";
import { Icon } from "./Icon";
const themeLabels = { system: "Sistema", light: "Claro", dark: "Oscuro" };
const identityLabels = { actual: "Actual", pastel: "Pastel" };
export function ThemeToggle() {
  const [theme, setTheme] = useState(() => validTheme(document.documentElement.dataset.theme));
  const [identity, setIdentity] = useState(() => validIdentity(document.documentElement.dataset.identity));
  const [open, setOpen] = useState(false);
  const container = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const id = useId();
  const close = () => { setOpen(false); trigger.current?.focus(); };
  useEffect(() => {
    if (!open) return;
    panel.current?.querySelector<HTMLInputElement>("input:checked")?.focus();
    const outside = (event: MouseEvent) => {
      if (event.target instanceof Node && !container.current?.contains(event.target)) setOpen(false);
    };
    document.addEventListener("click", outside);
    return () => document.removeEventListener("click", outside);
  }, [open]);
  return <div className="appearance-control" ref={container} onKeyDown={event => {
    if (event.key === "Escape" && open) {
      // El Escape interior cierra sólo este nivel, no la configuración padre.
      event.preventDefault(); event.stopPropagation(); close();
    }
  }}>
    <button ref={trigger} className="icon-button" type="button" aria-expanded={open}
      aria-controls={id} aria-label={"Tema " + themeLabels[theme].toLowerCase() + ". Identidad " + identityLabels[identity]}
      title="Identidad visual y apariencia" onClick={() => {
        if (open) { close(); return; }
        // Los atributos siguen siendo la fuente de verdad aunque el control siga montado.
        setTheme(validTheme(document.documentElement.dataset.theme));
        setIdentity(validIdentity(document.documentElement.dataset.identity));
        setOpen(true);
      }}>
      <Icon name={theme === "system" ? "monitor" : theme === "light" ? "sun" : "moon"} />
    </button>
    {open && <div id={id} ref={panel} className="appearance-popover" role="region" aria-label="Preferencias visuales">
      <fieldset><legend>Identidad visual</legend>
        {identities.map(value => <label className="appearance-option" key={value}>
          <input type="radio" name={id + "-identity"} value={value} checked={identity === value}
            aria-checked={identity === value} onChange={() => {
              applyPreference("identity", value); setIdentity(value);
            }} />
          <span className={"appearance-palette palette-" + value} aria-hidden="true"><i /><i /><i /></span>
          <span>{identityLabels[value]}</span>
          <span className="appearance-check" aria-hidden="true">{identity === value && <Icon name="check" />}</span>
        </label>)}
      </fieldset>
      <fieldset><legend>Apariencia</legend>
        {themes.map(value => <label className="appearance-option" key={value}>
          <input type="radio" name={id + "-theme"} value={value} checked={theme === value}
            aria-checked={theme === value} onChange={() => {
              applyPreference("theme", value); setTheme(value);
            }} />
          <Icon name={value === "system" ? "monitor" : value === "light" ? "sun" : "moon"} />
          <span>{themeLabels[value]}</span>
          <span className="appearance-check" aria-hidden="true">{theme === value && <Icon name="check" />}</span>
        </label>)}
      </fieldset>
    </div>}
  </div>;
}
