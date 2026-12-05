export const API_BASE = "/api/v1";

export interface HealthReport {
  status: string;
  version: string;
  engines: { libraries: Record<string, string | null>; office_converter: boolean };
  limits: { max_upload_mb: number; max_pages: number };
}

export interface ApiErrorBody {
  error: { code: string; message: string; details?: unknown };
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message);
  }
}

/** Turn a non-OK response into an ApiError, reading the spec's {error:{code,message}} envelope. */
export async function toApiError(res: Response): Promise<ApiError> {
  try {
    const body = (await res.json()) as Partial<ApiErrorBody>;
    if (body.error?.code) return new ApiError(res.status, body.error.code, body.error.message);
  } catch {
    // Body was not JSON; fall through to a generic error.
  }
  return new ApiError(res.status, `http_${res.status}`, res.statusText || "Request failed");
}

export async function fetchHealth(fetchImpl: typeof fetch = fetch): Promise<HealthReport> {
  const res = await fetchImpl(`${API_BASE}/health`);
  if (!res.ok) throw await toApiError(res);
  return (await res.json()) as HealthReport;
}
