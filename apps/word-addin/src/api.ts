/** Client for the PDF Studio API, reached through the add-in's own origin (/api is proxied). */

export const API_BASE = "/api/v1";
const DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message);
  }
}

export interface Health {
  ok: boolean;
  officeConverter: boolean;
  maxUploadBytes: number;
}

export interface PdfResult {
  blob: Blob;
  warnings: string[];
}

interface JobStatus {
  job_id: string;
  status: "queued" | "running" | "done" | "failed";
  status_url: string;
  result_url?: string;
  error?: { code: string; message: string };
}

export interface ConvertOptions {
  fetchImpl?: typeof fetch;
  pollIntervalMs?: number;
  maxWaitMs?: number;
  sleep?: (ms: number) => Promise<void>;
}

async function toApiError(res: Response): Promise<ApiError> {
  try {
    const body = (await res.json()) as { error?: { code?: string; message?: string } };
    if (body.error?.code) return new ApiError(res.status, body.error.code, body.error.message ?? "Request failed");
  } catch {
    // Not a JSON error body.
  }
  return new ApiError(res.status, `http_${res.status}`, res.statusText || "Request failed");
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

/** Only follow job URLs that stay on this origin under the API path. */
function sameOriginApiPath(url: string | undefined): string {
  if (!url || !url.startsWith(`${API_BASE}/`) || url.includes("//") || url.includes("..")) {
    throw new ApiError(0, "bad_job_url", "The service returned an unexpected job address");
  }
  return url;
}

async function pdfFrom(res: Response): Promise<PdfResult> {
  const type = res.headers.get("Content-Type") ?? "";
  if (!type.startsWith("application/pdf")) {
    throw new ApiError(res.status, "unexpected_response", "The service did not return a PDF");
  }
  return { blob: await res.blob(), warnings: parseWarnings(res.headers.get("X-Warnings")) };
}

const realSleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

export async function fetchHealth(fetchImpl: typeof fetch = fetch): Promise<Health> {
  let res: Response;
  try {
    res = await fetchImpl(`${API_BASE}/health`);
  } catch {
    return { ok: false, officeConverter: false, maxUploadBytes: 0 };
  }
  if (!res.ok) return { ok: false, officeConverter: false, maxUploadBytes: 0 };
  const body = (await res.json()) as {
    engines?: { office_converter?: boolean };
    limits?: { max_upload_mb?: number };
  };
  return {
    ok: true,
    officeConverter: body.engines?.office_converter === true,
    maxUploadBytes: (body.limits?.max_upload_mb ?? 50) * 1024 * 1024,
  };
}

/** Send .docx bytes to the Office-to-PDF endpoint and return the PDF, polling if it becomes a job. */
export async function convertDocx(
  bytes: Uint8Array,
  filename: string,
  { fetchImpl = fetch, pollIntervalMs = 1500, maxWaitMs = 5 * 60_000, sleep = realSleep }: ConvertOptions = {},
): Promise<PdfResult> {
  const form = new FormData();
  form.append("file", new Blob([bytes as BlobPart], { type: DOCX_MIME }), filename);

  let res: Response;
  try {
    res = await fetchImpl(`${API_BASE}/pdf/convert/office`, { method: "POST", body: form });
  } catch {
    throw new ApiError(0, "network_error", "Could not reach PDF Studio. Is it running?");
  }
  if (res.status === 200) return pdfFrom(res);
  if (res.status !== 202) throw await toApiError(res);

  let job = (await res.json()) as JobStatus;
  let waited = 0;
  for (;;) {
    if (job.status === "failed") {
      throw new ApiError(422, job.error?.code ?? "job_failed", job.error?.message ?? "Conversion failed");
    }
    if (job.status === "done") {
      const result = await fetchImpl(sameOriginApiPath(job.result_url));
      if (!result.ok) throw await toApiError(result);
      return pdfFrom(result);
    }
    if (waited >= maxWaitMs) throw new ApiError(0, "timeout", "The conversion is taking too long");
    await sleep(pollIntervalMs);
    waited += pollIntervalMs;
    const status = await fetchImpl(sameOriginApiPath(job.status_url));
    if (!status.ok) throw await toApiError(status);
    job = (await status.json()) as JobStatus;
  }
}

/** Where the PDF Studio web app (and its editor) runs; `docker compose up` publishes it here. */
export const EDITOR_ORIGIN = "http://localhost:8080";
const EDIT_PATH = /^\/edit\?doc=[A-Za-z0-9_-]{1,128}$/;

/**
 * Hand a PDF to PDF Studio's editor: store it with POST /documents and return the editor URL.
 * The stored copy expires on the server (about an hour).
 */
export async function handOffToEditor(
  pdf: Blob,
  filename: string,
  fetchImpl: typeof fetch = fetch,
): Promise<string> {
  const form = new FormData();
  form.append("file", pdf, filename);
  let res: Response;
  try {
    res = await fetchImpl(`${API_BASE}/documents`, { method: "POST", body: form });
  } catch {
    throw new ApiError(0, "network_error", "Could not reach PDF Studio. Is it running?");
  }
  if (res.status !== 201) throw await toApiError(res);
  const body = (await res.json()) as { edit_path?: string };
  if (!body.edit_path || !EDIT_PATH.test(body.edit_path)) {
    throw new ApiError(0, "unexpected_response", "The service returned an unexpected editor address");
  }
  return `${EDITOR_ORIGIN}${body.edit_path}`;
}
