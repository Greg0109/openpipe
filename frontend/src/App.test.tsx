import { QueryClient } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeAll, describe, expect, it } from "vitest";
import App from "./App";
import { StatusPill } from "./components/StatusPill";
import { installMockApi } from "./mock";

describe("StatusPill", () => {
  it("renders the label and tone", () => {
    render(<StatusPill status="failed" />);
    const pill = screen.getByText("Failed").closest(".pill");
    expect(pill).toHaveAttribute("data-tone", "failed");
  });
});

describe("App (mock API)", () => {
  beforeAll(() => installMockApi());

  it("renders the shell and dashboard", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<App client={client} live={false} />);
    expect(
      await screen.findByRole("link", { name: /runs/i }, { timeout: 4000 }),
    ).toBeInTheDocument();
  });
});

describe("Debug page (mock API)", () => {
  beforeAll(() => installMockApi());

  it("shows engine figures and run charts", async () => {
    window.history.pushState({}, "", "/debug");
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<App client={client} live={false} />);
    expect(await screen.findByText("Live containers", {}, { timeout: 4000 })).toBeInTheDocument();
    expect(await screen.findByText("act-CI-build", {}, { timeout: 4000 })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Duration of recent runs" })).toBeInTheDocument();
    window.history.pushState({}, "", "/");
  });
});

describe("Runs page history cleanup (mock API)", () => {
  beforeAll(() => installMockApi());

  it("clears the finished runs after a confirmation", async () => {
    window.history.pushState({}, "", "/runs");
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<App client={client} live={false} />);
    const clear = await screen.findByRole("button", { name: /clear history/i }, { timeout: 4000 });
    await waitFor(() => expect(clear).toBeEnabled());
    fireEvent.click(clear);
    fireEvent.click(await screen.findByRole("button", { name: "Delete runs" }));
    expect(await screen.findByText(/Deleted \d+ runs?/, {}, { timeout: 4000 })).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("button", { name: "Delete run" })).toBeNull());
    window.history.pushState({}, "", "/");
  });
});
