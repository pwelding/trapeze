import { describe, expect, it, vi } from "vitest";
import { ApiError, convertDocx, fetchHealth } from "./api";

const pdf = (warnings?: string[]) =>
  new Response("%PDF-1.7", {
    status: 200,
    headers: {
      "Content-Type": "application/pdf",
      ...(warnings ? { "X-Warnings": JSON.stringify(warnings) } : {}),
    },
  });
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const noSleep = async () => {};

describe("convertDocx", () => {
  it("uploads the document as .docx to the office endpoint and returns the PDF", async () => {
    const fetchImpl = vi.fn(async () => pdf(["Font Foo replaced"]));
    const out = await convertDocx(new Uint8Array([1, 2]), "Report.docx", { fetchImpl });
    expect(out.warnings).toEqual(["Font Foo replaced"]);
    expect(await out.blob.text()).toBe("%PDF-1.7");
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/v1/pdf/convert/office");
    const file = (init.body as FormData).get("file") as File;
    expect(file.name).toBe("Report.docx");
    expect(file.type).toContain("wordprocessingml");
    expect(file.size).toBe(2);
  });

  it("polls a long conversion until it is done", async () => {
    const fetchImpl = vi
      .fn()
      .mockResolvedValueOnce(json(202, { job_id: "j1", status: "queued", status_url: "/api/v1/jobs/j1" }))
      .mockResolvedValueOnce(json(200, { job_id: "j1", status: "running", status_url: "/api/v1/jobs/j1" }))
      .mockResolvedValueOnce(
        json(200, { job_id: "j1", status: "done", status_url: "/api/v1/jobs/j1", result_url: "/api/v1/jobs/j1/result" }),
      )
      .mockResolvedValueOnce(pdf());
    const out = await convertDocx(new Uint8Array([1]), "a.docx", { fetchImpl, sleep: noSleep });
    expect(out.warnings).toEqual([]);
    expect(fetchImpl.mock.calls.map((c) => c[0])).toEqual([
      "/api/v1/pdf/convert/office",
      "/api/v1/jobs/j1",
      "/api/v1/jobs/j1",
      "/api/v1/jobs/j1/result",
    ]);
  });

  it("reports a failed job with the server's message", async () => {
    const fetchImpl = vi
      .fn()
      .mockResolvedValueOnce(
        json(202, { job_id: "j", status: "failed", status_url: "/api/v1/jobs/j", error: { code: "conversion_failed", message: "Bad file" } }),
      );
    await expect(convertDocx(new Uint8Array([1]), "a.docx", { fetchImpl })).rejects.toMatchObject({
      code: "conversion_failed",
      message: "Bad file",
    });
  });

  it("refuses to follow a job URL that leaves the API", async () => {
    const fetchImpl = vi
      .fn()
      .mockResolvedValueOnce(json(202, { job_id: "j", status: "queued", status_url: "https://evil.example/x" }));
    await expect(convertDocx(new Uint8Array([1]), "a.docx", { fetchImpl, sleep: noSleep })).rejects.toMatchObject({
      code: "bad_job_url",
    });
    expect(fetchImpl).toHaveBeenCalledOnce();
  });

  it("gives up after the maximum wait", async () => {
    const queued = () => json(200, { job_id: "j", status: "running", status_url: "/api/v1/jobs/j" });
    const fetchImpl = vi.fn(async () => queued());
    fetchImpl.mockResolvedValueOnce(json(202, { job_id: "j", status: "queued", status_url: "/api/v1/jobs/j" }));
    await expect(
      convertDocx(new Uint8Array([1]), "a.docx", { fetchImpl, sleep: noSleep, pollIntervalMs: 10, maxWaitMs: 30 }),
    ).rejects.toMatchObject({ code: "timeout" });
  });

  it("turns the error envelope into an ApiError", async () => {
    const fetchImpl = vi.fn(async () => json(400, { error: { code: "password_protected", message: "Remove the password" } }));
    const err = await convertDocx(new Uint8Array([1]), "a.docx", { fetchImpl }).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({ status: 400, code: "password_protected", message: "Remove the password" });
  });

  it("explains a network failure", async () => {
    const fetchImpl = vi.fn(async () => {
      throw new TypeError("Failed to fetch");
    });
    await expect(convertDocx(new Uint8Array([1]), "a.docx", { fetchImpl })).rejects.toMatchObject({
      code: "network_error",
    });
  });

  it("rejects a 200 response that is not a PDF", async () => {
    const fetchImpl = vi.fn(async () => new Response("<html>", { status: 200, headers: { "Content-Type": "text/html" } }));
    await expect(convertDocx(new Uint8Array([1]), "a.docx", { fetchImpl })).rejects.toMatchObject({
      code: "unexpected_response",
    });
  });
});

describe("fetchHealth", () => {
  it("reads the converter flag and upload limit", async () => {
    const fetchImpl = vi.fn(async () =>
      json(200, { status: "ok", engines: { office_converter: true }, limits: { max_upload_mb: 20 } }),
    );
    expect(await fetchHealth(fetchImpl)).toEqual({ ok: true, officeConverter: true, maxUploadBytes: 20 * 1024 * 1024 });
  });

  it("reports not running when the service is unreachable", async () => {
    const fetchImpl = vi.fn(async () => {
      throw new TypeError("Failed to fetch");
    });
    expect((await fetchHealth(fetchImpl)).ok).toBe(false);
  });
});
