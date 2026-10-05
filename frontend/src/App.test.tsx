import { QueryClient } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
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
