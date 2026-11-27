/** Mantener los valores permitidos sincronizados con el arranque de index.html. */
export const themes = ["system", "light", "dark"] as const;
export const identities = ["actual", "pastel"] as const;
export type Theme = typeof themes[number];
export type Identity = typeof identities[number];
type Attributes = { theme?: string; identity?: string };
type PreferenceStorage = Pick<Storage, "getItem" | "setItem">;
export function validTheme(value: unknown): Theme {
  return themes.includes(value as Theme) ? value as Theme : "system";
}
export function validIdentity(value: unknown): Identity {
  return identities.includes(value as Identity) ? value as Identity : "actual";
}
function storage(): PreferenceStorage | undefined {
  try { return globalThis.localStorage; } catch { return undefined; }
}
export function readAppearance(source = storage()) {
  const read = (key: string) => { try { return source?.getItem(key); } catch { return null; } };
  return { theme: validTheme(read("supermercado-theme")), identity: validIdentity(read("supermercado-identity")) };
}
/** Cada eje se aplica solo: cambiar la identidad nunca modifica el modo ni la venta. */
export function applyPreference(axis: "theme" | "identity", value: unknown,
  attributes: Attributes = document.documentElement.dataset, source = storage()) {
  const next = axis === "theme" ? validTheme(value) : validIdentity(value);
  if (next === "system" || next === "actual") delete attributes[axis];
  else attributes[axis] = next;
  try { source?.setItem("supermercado-" + axis, next); } catch { /* Sigue activa en esta sesión. */ }
  return next;
}
