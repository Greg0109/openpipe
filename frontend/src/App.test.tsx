import { render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import App from "./App";

afterEach(() => vi.restoreAllMocks());

test("renders the message returned by the backend", async () => {
  vi.spyOn(globalThis, "fetch").mockResolvedValue(
    new Response(JSON.stringify({ item_id: 1, message: "Hello World!" })),
  );

  render(<App />);

  expect(await screen.findByTestId("message")).toHaveTextContent("Hello World!");
  expect(screen.getByRole("heading", { name: "OpenPipe" })).toBeInTheDocument();
});

test("shows an error when the backend fails", async () => {
  vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("nope", { status: 500 }));

  render(<App />);

  expect(await screen.findByRole("alert")).toHaveTextContent("API error: 500");
});
