import { describe, expect, it, vi } from "vitest";
import { fetchHealth, toApiError } from "./api";

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

describe("fetchHealth", () => {
  it("returns the report on success", async () => {
    const report = { status: "ok", version: "0.1.0" };
    const fetchImpl = vi.fn().mockResolvedValue(json(report));
    await expect(fetchHealth(fetchImpl)).resolves.toEqual(report);
    expect(fetchImpl).toHaveBeenCalledWith("/api/v1/health");
  });

  it("throws an ApiError built from the error envelope", async () => {
    const fetchImpl = vi
      .fn()
      .mockResolvedValue(json({ error: { code: "internal_error", message: "boom" } }, 500));
    await expect(fetchHealth(fetchImpl)).rejects.toMatchObject({
      status: 500,
      code: "internal_error",
      message: "boom",
    });
  });
});

describe("toApiError", () => {
  it("falls back when the body is not JSON", async () => {
    const err = await toApiError(new Response("nope", { status: 502, statusText: "Bad Gateway" }));
    expect(err).toMatchObject({ status: 502, code: "http_502", message: "Bad Gateway" });
  });
});

describe("parseWarnings", async () => {
  const { parseWarnings } = await import("./api");
  it("parses the JSON array header and tolerates junk", () => {
    expect(parseWarnings('["a","b"]')).toEqual(["a", "b"]);
    expect(parseWarnings(null)).toEqual([]);
    expect(parseWarnings("not json")).toEqual([]);
  });
});

describe("waitForJob", async () => {
  const { waitForJob } = await import("./api");
  const job = { job_id: "j", status: "running" as const, status_url: "/api/v1/jobs/j" };

  it("polls until done, then downloads the result", async () => {
    const fetchImpl = vi
      .fn()
      .mockResolvedValueOnce(json({ ...job, status: "done", result_url: "/api/v1/jobs/j/result" }))
      .mockResolvedValueOnce(
        new Response("%PDF", { status: 200, headers: { "X-Warnings": '["note"]', "Content-Disposition": 'attachment; filename="converted.pdf"' } }),
      );
    const res = await waitForJob(job, fetchImpl, 0);
    expect(fetchImpl).toHaveBeenNthCalledWith(1, "/api/v1/jobs/j");
    expect(fetchImpl).toHaveBeenNthCalledWith(2, "/api/v1/jobs/j/result");
    expect(res.warnings).toEqual(["note"]);
    expect(res.filename).toBe("converted.pdf");
  });

  it("surfaces a failed job's error", async () => {
    const fetchImpl = vi
      .fn()
      .mockResolvedValueOnce(json({ ...job, status: "failed", error: { code: "conversion_timeout", message: "too slow" } }));
    await expect(waitForJob(job, fetchImpl, 0)).rejects.toMatchObject({ code: "conversion_timeout", message: "too slow" });
  });
});
