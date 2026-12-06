import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";

describe("App", () => {
  beforeEach(() => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ status: "ok", version: "0.1.0" }), { status: 200 }),
      ),
    );
  });
  afterEach(() => vi.unstubAllGlobals());

  it("shows the three workspaces and the service status", async () => {
    render(<App />);
    const tabs = screen.getAllByRole("tab");
    expect(tabs.map((t) => t.textContent)).toEqual(["Create", "Convert", "Edit"]);
    expect(await screen.findByText("Service online (v0.1.0)")).toBeTruthy();
  });

  it("switches workspace by click and arrow keys", async () => {
    const user = userEvent.setup();
    render(<App />);
    await user.click(screen.getByRole("tab", { name: "Edit" }));
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Edit");
    expect(screen.getByRole("tab", { name: "Edit" }).getAttribute("aria-selected")).toBe("true");
    await user.keyboard("{ArrowRight}");
    expect(document.activeElement).toBe(screen.getByRole("tab", { name: "Create" }));
    expect(screen.getByRole("tabpanel", { name: "Create" })).toBeTruthy();
  });

  it("opens the workspace named in the path and keeps the path in step", async () => {
    window.history.replaceState(null, "", "/convert");
    const user = userEvent.setup();
    render(<App />);
    expect(screen.getByRole("tab", { name: "Convert" }).getAttribute("aria-selected")).toBe("true");
    await user.click(screen.getByRole("tab", { name: "Edit" }));
    expect(window.location.pathname).toBe("/edit");
    window.history.replaceState(null, "", "/");
  });

  it("reports when the service is down", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("network")));
    render(<App />);
    expect(await screen.findByText("Service unavailable")).toBeTruthy();
  });
});
