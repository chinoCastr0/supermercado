// Only e2e/vite.config.mjs resolves this module. Production has no test switch.
import { useSyncExternalStore } from "react";
let identity = JSON.parse(sessionStorage.getItem("e2e-identity") || '{"org":"org_e2e_default_a","role":"admin"}');
const listeners = new Set();
const subscribe = fn => { listeners.add(fn); return () => listeners.delete(fn); };
const snapshot = () => identity;
export function useAuth() {
  const current = useSyncExternalStore(subscribe, snapshot);
  return { isLoaded: true, isSignedIn: true, orgId: current.org,
    userId: `user_e2e_${current.role}`, orgRole: `org:${current.role}`,
    has: ({ permission }) => current.role === "admin" || permission === "org:products:read" };
}
export const getToken = async () => `e2e:${identity.org}:${identity.role}`;
export const useClerk = () => ({ session: {} });
export const ClerkProvider = ({ children }) => children;
export const UserButton = ({ showName }) => <button type="button" style={{ minHeight: 44, flex: 1 }} aria-label="Sesión de prueba"><span aria-hidden="true">◉ </span>{showName && "Usuario de prueba"}</button>;
export function OrganizationSwitcher() {
  useSyncExternalStore(subscribe, snapshot);
  const base = identity.org.slice(0, -1);
  return <label>Organización de prueba<select value={identity.org} onChange={event => {
    identity = { ...identity, org: event.target.value };
    sessionStorage.setItem("e2e-identity", JSON.stringify(identity));
    for (const notify of listeners) notify();
  }}><option value={`${base}a`}>Negocio A</option><option value={`${base}b`}>Negocio B</option></select></label>;
}
export const SignIn = () => <p>Login simulado</p>;
export const OrganizationList = OrganizationSwitcher;
export const TaskChooseOrganization = OrganizationSwitcher;
