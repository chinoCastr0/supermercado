/** Transporte compartido: autenticación, errores HTTP y respuestas JSON. */
import { getToken } from "@clerk/react";
import { forbiddenMessage } from "../utils/permissions";

export const API_URL = (
  import.meta.env.VITE_API_URL ?? "/api"
).replace(/\/$/, "");

/** Extrae el mensaje de un body FastAPI ya leído. */
export function extractErrorMessage(data: unknown): string {
  const detail = data && typeof data === "object" && "detail" in data ? data.detail : null;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const messages = detail.map((error: unknown) =>
      error && typeof error === "object" && "msg" in error ? error.msg : null,
    ).filter((message): message is string => typeof message === "string" && Boolean(message));
    if (messages.length) return messages.join(" ");
  }
  if (detail && typeof detail === "object" && "message" in detail &&
      typeof detail.message === "string" && detail.message) return detail.message;
  return "No se pudo completar la operación.";
}

/** Mensaje legible de una respuesta fallida; los 403 explican el permiso faltante. */
export async function readError(response: Response): Promise<string> {
  let data: unknown = null;
  try {
    data = await response.json();
  } catch {
    // Cuerpo vacío o no JSON: se usa el mensaje genérico.
  }
  return response.status === 403
    ? forbiddenMessage(data)
    : extractErrorMessage(data);
}

/** fetch con el token de sesión de Clerk adjunto; usarlo en vez de fetch directo. */
export async function authFetch(
  input: string,
  init?: RequestInit,
): Promise<Response> {
  // getToken() explota fuera de un browser con Clerk cargado (p. ej. en los
  // tests de Node): sin sesión disponible, seguimos sin Authorization.
  const token = await getToken().catch(() => null);
  const headers = new Headers(init?.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  return fetch(input, { ...init, headers });
}

/** Error HTTP con estado y cuerpo JSON (si lo hay); su mensaje es el legible de readError. */
export class HttpError extends Error {
  status: number;
  body: unknown;
  constructor(message: string, status: number, body: unknown) {
    super(message);
    this.name = "HttpError";
    this.status = status;
    this.body = body;
  }
}

/** Envía la petición y convierte respuestas no exitosas en HttpError; 204 no tiene JSON. */
export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await authFetch(`${API_URL}${path}`, init);
  if (!response.ok) {
    let body: unknown = null;
    try {
      body = await response.clone().json();
    } catch {
      // Sin JSON: el conflicto no es estructurado.
    }
    throw new HttpError(await readError(response), response.status, body);
  }
  return response.status === 204
    ? (undefined as T)
    : (response.json() as Promise<T>);
}

