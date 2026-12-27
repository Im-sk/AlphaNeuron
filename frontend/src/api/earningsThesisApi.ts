import { formatApiErrorBody } from "@/lib/apiError";
import { authHeaders, clearToken } from "@/lib/authToken";
import type {
  GuidanceInput,
  GuidanceItemEval,
  ThesisCompany,
  ThesisOverview,
} from "@/types/earningsThesis";

const BASE = "";
const REQUEST_TIMEOUT_MS = 25_000;

type RequestOpts = RequestInit & { skipAuth?: boolean; timeoutMs?: number };

async function request<T>(path: string, init?: RequestOpts): Promise<T> {
  const { skipAuth, timeoutMs, ...raw } = init ?? {};
  const cap = timeoutMs ?? REQUEST_TIMEOUT_MS;
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), cap);
  try {
    const res = await fetch(`${BASE}${path}`, {
      ...raw,
      signal: controller.signal,
      headers: {
        Accept: "application/json",
        ...(skipAuth ? {} : authHeaders()),
        ...(raw.body && !(raw.body instanceof FormData)
          ? { "Content-Type": "application/json" }
          : {}),
        ...(raw.headers ?? {}),
      },
    });
    if (res.status === 401) {
      clearToken();
      try {
        window.dispatchEvent(new CustomEvent("pa:auth:logout"));
      } catch {
        /* ignore */
      }
    }
    if (!res.ok) {
      const text = await res.text().catch(() => "");
      throw new Error(formatApiErrorBody(text, res.status));
    }
    if (res.status === 204) return undefined as T;
    return (await res.json()) as T;
  } catch (e: unknown) {
    const aborted =
      (e instanceof DOMException && e.name === "AbortError") ||
      (e instanceof Error && e.name === "AbortError");
    if (aborted) {
      throw new Error(
        `Request timed out after ${cap / 1000}s (${path.split("?")[0] || path}).`
      );
    }
    throw e;
  } finally {
    clearTimeout(timeoutId);
  }
}

const json = (method: string, body: unknown): RequestOpts => ({
  method,
  body: JSON.stringify(body),
});

export const earningsThesisApi = {
  overview: (accounts = "all") =>
    request<ThesisOverview>(`/api/earnings-thesis/overview?accounts=${encodeURIComponent(accounts)}`),
  company: (symbol: string) =>
    request<ThesisCompany>(`/api/earnings-thesis/${encodeURIComponent(symbol)}`),
  addGuidance: (symbol: string, body: GuidanceInput) =>
    request<GuidanceItemEval>(
      `/api/earnings-thesis/${encodeURIComponent(symbol)}/guidance`,
      json("POST", body)
    ),
  updateGuidance: (id: number, body: Partial<GuidanceInput>) =>
    request<GuidanceItemEval>(`/api/earnings-thesis/guidance/${id}`, json("PUT", body)),
  deleteGuidance: (id: number) =>
    request<{ deleted: number }>(`/api/earnings-thesis/guidance/${id}`, { method: "DELETE" }),
  setActual: (id: number, body: { value: number | null; asof?: string | null; note?: string | null }) =>
    request<GuidanceItemEval>(`/api/earnings-thesis/guidance/${id}/actual`, json("PUT", body)),
};
