import { API_BASE, ApiError, parseWarnings, toApiError } from "../api";
import type { InspectResult, Operation } from "./types";

export interface Applied {
  blob: Blob;
  warnings: string[];
  /** application/pdf, or application/zip when the last operation was split. */
  type: string;
}

function form(pdf: Blob, password?: string): FormData {
  const body = new FormData();
  body.append("file", pdf, "document.pdf");
  if (password) body.append("password", password);
  return body;
}

async function send(path: string, body: FormData): Promise<Response> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, { method: "POST", body });
  } catch {
    throw new ApiError(0, "network_error", "Could not reach the service");
  }
  if (!res.ok) throw await toApiError(res);
  return res;
}

export async function inspectPdf(pdf: Blob, password?: string): Promise<InspectResult> {
  const res = await send("/pdf/edit/inspect", form(pdf, password));
  return (await res.json()) as InspectResult;
}

export async function applyOps(
  pdf: Blob,
  operations: Operation[],
  attachments: File[] = [],
  password?: string,
): Promise<Applied> {
  const body = form(pdf, password);
  body.append("operations", JSON.stringify(operations));
  for (const file of attachments) body.append("attachments", file, file.name);
  const res = await send("/pdf/edit/apply", body);
  const type = res.headers.get("Content-Type")?.split(";")[0] ?? "application/pdf";
  return { blob: await res.blob(), warnings: parseWarnings(res.headers.get("X-Warnings")), type };
}

/** Fetch a PDF handed to the editor with POST /documents (for example by the Word add-in). */
export async function fetchHandoff(id: string): Promise<Blob> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}/documents/${encodeURIComponent(id)}`);
  } catch {
    throw new ApiError(0, "network_error", "Could not reach the service");
  }
  if (!res.ok) throw await toApiError(res);
  return res.blob();
}
