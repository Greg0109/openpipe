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
