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

export interface PdfResult {
  blob: Blob;
  warnings: string[];
  filename: string;
}

export function parseWarnings(header: string | null): string[] {
  if (!header) return [];
  try {
    const parsed: unknown = JSON.parse(header);
    return Array.isArray(parsed) ? parsed.map(String) : [];
  } catch {
    return [];
  }
}

function filenameFrom(disposition: string | null, fallback: string): string {
  const match = disposition?.match(/filename="([^"]+)"/);
  return match ? match[1] : fallback;
}

/**
 * POST a JSON body or FormData and receive a PDF. Uses XMLHttpRequest because fetch cannot
 * report upload progress. `onProgress` receives 0..1 for the upload phase.
 */
export function postForPdf(
  path: string,
  body: FormData | Record<string, unknown>,
  onProgress?: (fraction: number) => void,
): Promise<PdfResult> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_BASE}${path}`);
    xhr.responseType = "blob";
    if (onProgress) {
      xhr.upload.onprogress = (e) => {
        if (e.lengthComputable) onProgress(e.loaded / e.total);
      };
    }
    xhr.onerror = () => reject(new ApiError(0, "network_error", "Could not reach the service"));
    xhr.onload = async () => {
      const blob = xhr.response as Blob;
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve({
          blob,
          warnings: parseWarnings(xhr.getResponseHeader("X-Warnings")),
          filename: filenameFrom(xhr.getResponseHeader("Content-Disposition"), "document.pdf"),
        });
        return;
      }
      const res = new Response(blob, { status: xhr.status, statusText: xhr.statusText });
      reject(await toApiError(res));
    };
    if (body instanceof FormData) {
      xhr.send(body);
    } else {
      xhr.setRequestHeader("Content-Type", "application/json");
      xhr.send(JSON.stringify(body));
    }
  });
}
