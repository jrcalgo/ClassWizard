import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";

import { keys } from "@/api/queries";
import { useRunSearch } from "@/features/search/useRunSearch";
import { usePlanStore } from "@/state/planStore";

import { audit } from "./fixtures";

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

function setup(recommendStatus = 200) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(keys.config, { chat_mode: "explain", google_enabled: false, email_enabled: false, audit_persistence: false });
  client.setQueryData(keys.me, { user: null });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      if (url.endsWith("/audit")) return json({ session_id: "a".repeat(32), audit, audit_id: null });
      if (url.endsWith("/recommend"))
        return recommendStatus === 200
          ? json({ session_id: "a".repeat(32), occupations: [], recommendations: [], unmatched: [] })
          : json({ detail: "database unavailable" }, recommendStatus);
      return json({}, 404);
    }),
  );
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  return renderHook(() => useRunSearch(), { wrapper });
}

describe("Search closes the menu", () => {
  beforeEach(() => {
    usePlanStore.setState({
      menuOpen: true,
      pendingFile: new File(["%PDF"], "audit.pdf", { type: "application/pdf" }),
      selectedCareers: { "15-1252.00": "Software Developers" },
      sessionId: null,
      audit: null,
      plan: null,
      searching: false,
    });
  });
  afterEach(() => vi.unstubAllGlobals());

  it("closes the menu once the search finishes", async () => {
    const { result } = setup();
    await act(() => result.current());
    await waitFor(() => expect(usePlanStore.getState().plan).not.toBeNull());
    expect(usePlanStore.getState().menuOpen).toBe(false);
  });

  it("also closes it when recommendations fail, since the canvas still shows the plan", async () => {
    const { result } = setup(503);
    await act(() => result.current());
    expect(usePlanStore.getState().plan?.recommendError).toMatch(/unavailable/);
    expect(usePlanStore.getState().menuOpen).toBe(false);
  });

  it("keeps the menu open when the search cannot start", async () => {
    usePlanStore.setState({ selectedCareers: {} });
    const { result } = setup();
    await act(() => result.current());
    expect(usePlanStore.getState().plan).toBeNull();
    expect(usePlanStore.getState().menuOpen).toBe(true);
  });
});
