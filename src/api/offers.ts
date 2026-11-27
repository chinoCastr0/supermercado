/** Solicitudes de tickets PDF transitorios con el mismo contrato binario que carteles. */
import { API_URL, authFetch, readError, HttpError } from "./http";

export const offersApi = {
  async generateTickets(items: { product_id: number; promo_text: string; copies: number }[]) {
    const response = await authFetch(`${API_URL}/offers/tickets`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ items }),
    });
    if (!response.ok) {
      const body: unknown = await response.clone().json().catch(() => null);
      throw new HttpError(await readError(response), response.status, body);
    }
    const disposition = response.headers.get("Content-Disposition") ?? "";
    return {
      blob: await response.blob(),
      filename: disposition.match(/filename="([^"]+)"/)?.[1] ?? "oferta.pdf",
    };
  },
};
