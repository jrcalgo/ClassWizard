import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, renderHook, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";

import { keys } from "@/api/queries";
import type { OccupationGroup, RecommendResponse } from "@/api/types";
import { TooltipProvider } from "@/components/ui/tooltip";
import { ChatDock } from "@/features/chat/ChatDock";
import { buildSkillGraph } from "@/features/graph/buildSkillGraph";
import { AuditUpload, CareerMenu } from "@/features/search/SearchMenu";
import { useRunSearch } from "@/features/search/useRunSearch";
import { TopBar } from "@/layout/TopBar";
import { filterGroups, groupCount } from "@/lib/careers";
import { MAX_CAREERS, auditSummary, enrichFromAudit, roleSets, shownRows, storableSeed } from "@/lib/plan";
import * as utils from "@/lib/utils";
import { usePlanStore } from "@/state/planStore";

import { audit } from "./fixtures";

const GROUPS: OccupationGroup[] = [
  {
    name: "Computer and Mathematical",
    subgroups: [
      { name: "Software and programming", occupations: [{ soc_code: "15-1252.00", title: "Software Developers" }] },
      { name: "Other computer & math", occupations: [{ soc_code: "15-2011.00", title: "Actuaries" }] },
    ],
  },
  {
    name: "Healthcare Practitioners and Technical",
    occupations: [
      { soc_code: "29-1141.00", title: "Registered Nurses" },
      { soc_code: "29-1141.01", title: "Acute Care Nurses" },
      { soc_code: "29-1228.00", title: "Physicians, All Other" },
      { soc_code: "29-1051.00", title: "Pharmacists" },
      { soc_code: "29-1123.00", title: "Physical Therapists" },
      { soc_code: "29-1127.00", title: "Speech-Language Pathologists" },
    ],
  },
];

function client(config = { chat_mode: "explain", accounts_enabled: true, google_enabled: false, email_enabled: false }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  qc.setQueryData(keys.config, config);
  qc.setQueryData(keys.me, { user: null });
  qc.setQueryData(keys.occupations, { groups: GROUPS });
  return qc;
}

function wrap(qc = client()) {
  return ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <TooltipProvider>{children}</TooltipProvider>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

beforeEach(() => {
  usePlanStore.setState({
    pendingFile: null,
    filename: null,
    sessionId: null,
    audit: null,
    fileRemoved: false,
    plan: null,
    messages: [],
    selectedCareers: {},
    menuOpen: true,
  });
});

describe("career groups", () => {
  it("filters every group and sub-group by title", () => {
    expect(filterGroups(GROUPS, "")).toBe(GROUPS);
    const nurses = filterGroups(GROUPS, "NURSE");
    expect(nurses.map((g) => g.name)).toEqual(["Healthcare Practitioners and Technical"]);
    expect(nurses[0].occupations?.map((o) => o.title)).toEqual(["Registered Nurses", "Acute Care Nurses"]);
    const actuary = filterGroups(GROUPS, "actuar");
    expect(actuary[0].subgroups?.map((s) => s.name)).toEqual(["Other computer & math"]);
    expect(groupCount(GROUPS[0])).toBe(2);
  });

  it("searches, opens matching groups, shows chips and keeps the 5-career limit", async () => {
    const user = userEvent.setup();
    render(<CareerMenu />, { wrapper: wrap() });
    await user.type(screen.getByRole("searchbox", { name: "Search careers" }), "nurse");
    expect(screen.getByText("2 matching careers")).toBeInTheDocument();
    await user.click(screen.getByLabelText("Registered Nurses"));
    const chips = screen.getByRole("list", { name: "Selected careers" });
    expect(within(chips).getByText("Registered Nurses")).toBeInTheDocument();
    await user.click(within(chips).getByRole("button", { name: "Remove Registered Nurses" }));
    expect(usePlanStore.getState().selectedCareers).toEqual({});

    await user.clear(screen.getByRole("searchbox", { name: "Search careers" }));
    await user.type(screen.getByRole("searchbox", { name: "Search careers" }), "a");
    for (const title of ["Pharmacists", "Physical Therapists", "Physicians, All Other", "Speech-Language Pathologists", "Software Developers"]) {
      await user.click(screen.getByLabelText(title));
    }
    expect(Object.keys(usePlanStore.getState().selectedCareers)).toHaveLength(MAX_CAREERS);
    expect(screen.getByLabelText("Acute Care Nurses").closest("button")).toBeDisabled();
  });
});

describe("uploaded file card", () => {
  it("replaces the drop box, and X brings it back", async () => {
    const user = userEvent.setup();
    render(<AuditUpload />, { wrapper: wrap() });
    expect(screen.getByRole("button", { name: "DegreeWorks audit (PDF)" })).toBeInTheDocument();

    act(() => usePlanStore.getState().setPendingFile(new File(["%PDF"], "my-audit.pdf")));
    expect(screen.queryByRole("button", { name: "DegreeWorks audit (PDF)" })).toBeNull();
    expect(screen.getByText("my-audit.pdf")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Remove my-audit.pdf" }));
    expect(screen.getByRole("button", { name: "DegreeWorks audit (PDF)" })).toBeInTheDocument();

    // After upload the card says so; X swaps the file but keeps the session.
    act(() => usePlanStore.getState().setAuditSession({ sessionId: "a".repeat(32), audit, filename: "my-audit.pdf" }));
    expect(screen.getByText("Uploaded")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Remove my-audit.pdf" }));
    expect(usePlanStore.getState().fileRemoved).toBe(true);
    expect(usePlanStore.getState().sessionId).toBe("a".repeat(32));
    expect(screen.getByRole("button", { name: "DegreeWorks audit (PDF)" })).toBeInTheDocument();
  });

  it("Search after removing the uploaded file asks for a new one", async () => {
    usePlanStore.setState({
      sessionId: "a".repeat(32),
      audit,
      filename: "my-audit.pdf",
      fileRemoved: true,
      selectedCareers: { "15-1252.00": "Software Developers" },
    });
    const fetchSpy = vi.fn();
    vi.stubGlobal("fetch", fetchSpy);
    const { result } = renderHook(() => useRunSearch(), { wrapper: wrap() });
    await act(() => result.current());
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(usePlanStore.getState().plan).toBeNull();
    vi.unstubAllGlobals();
  });
});

describe("plan assistant arrow", () => {
  it("shows one arrow: up to expand, down to shrink", () => {
    usePlanStore.setState({ plan: { prefs: { filename: "", careers: [], credits: 15, include_summer: true, priority: "Finish sooner" }, recommendation: null, recommendError: null, searchId: null } });
    const onToggle = vi.fn();
    const { rerender } = render(<ChatDock collapsed={false} expanded={false} onToggleSize={onToggle} />, { wrapper: wrap() });
    const header = screen.getByRole("heading", { name: "Plan assistant" }).parentElement as HTMLElement;
    expect(within(header).getAllByRole("button")).toHaveLength(1);
    const expand = screen.getByRole("button", { name: "Expand chat" });
    expect(expand.querySelector(".lucide-chevron-up")).not.toBeNull();
    fireEvent.click(expand);
    expect(onToggle).toHaveBeenCalledTimes(1);
    rerender(<ChatDock collapsed={false} expanded onToggleSize={onToggle} />);
    expect(screen.getByRole("button", { name: "Shrink chat" }).querySelector(".lucide-chevron-down")).not.toBeNull();
  });

  it("locks the input on a reopened search until the PDF is uploaded", () => {
    usePlanStore.setState({ plan: { prefs: { filename: "", careers: [], credits: 15, include_summer: true, priority: "Finish sooner" }, recommendation: null, recommendError: null, searchId: "s1", needsAudit: true } });
    render(<ChatDock collapsed={false} expanded={false} onToggleSize={() => undefined} />, { wrapper: wrap() });
    expect(screen.getByText("Upload your DegreeWorks PDF to continue this conversation.")).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Ask about this plan" })).toBeDisabled();
  });
});

describe("logo", () => {
  it("reloads the app from the start", async () => {
    const reload = vi.spyOn(utils, "reloadApp").mockImplementation(() => undefined);
    render(<TopBar />, { wrapper: wrap() });
    await userEvent.setup().click(screen.getByTitle("Start over"));
    expect(reload).toHaveBeenCalledTimes(1);
    reload.mockRestore();
  });

  it("hides Sign in when account storage is unavailable", () => {
    render(<TopBar />, { wrapper: wrap(client({ chat_mode: "explain", accounts_enabled: false, google_enabled: false, email_enabled: false })) });
    expect(screen.queryByRole("button", { name: "Sign in" })).toBeNull();
  });
});

describe("saved searches never carry the audit", () => {
  const result = {
    occupations: [{ soc_code: "15-1252.00", title: "Software Developers" }],
    unmatched: [],
    recommendations: [
      { code: "ITSC 3155", title: "Software Engineering", credits: 3, score: 4, requirement_blocks: [], prerequisites: [{ code: "ITSC 2214" }, { code: "ITSC 9999" }] },
      { code: "ITSC 3160", title: "Database Design", credits: 3, score: 3, requirement_blocks: [], prerequisites: [] },
    ],
  } as unknown as RecommendResponse;

  it("stores a seed without file name or audit summary", () => {
    const prefs = { filename: "secret-audit.pdf", careers: [{ soc_code: "15-1252.00", title: "Software Developers" }] };
    const seed = storableSeed(prefs, result);
    expect(seed).toContain("ITSC 3155 Software Engineering");
    expect(seed).not.toContain("secret-audit.pdf");
    expect(seed).not.toContain(auditSummary(audit));
    expect(seed).not.toContain(audit.major);
  });

  it("restores prerequisite status and requirements from a re-uploaded audit without re-ranking", () => {
    const withBlocks = { ...audit, courses_not_taken: [{ block: "Major", text: "", course_codes: ["ITSC 3155"] }] };
    const enriched = enrichFromAudit(result, withBlocks);
    expect(enriched.recommendations.map((r) => r.code)).toEqual(["ITSC 3155", "ITSC 3160"]);
    expect(enriched.recommendations[0].prerequisites).toEqual([
      { code: "ITSC 2214", met: true },
      { code: "ITSC 9999", met: false },
    ]);
    expect(enriched.recommendations[0].requirement_blocks).toEqual(["Major"]);
  });

  it("draws the saved courses per role even before the audit is back", () => {
    const careers = [{ soc_code: "15-1252.00", title: "Software Developers" }];
    const roles = roleSets(result, careers).map((role) => ({
      role,
      shown: shownRows({}, role),
      plan: undefined,
      status: "needs-audit" as const,
    }));
    const graph = buildSkillGraph(roles, null, ["15-1252.00"]);
    expect(graph.sample).toBe(false);
    expect(graph.nodes.filter((n) => n.id.startsWith("current:"))).toHaveLength(0);
    expect(graph.nodes.filter((n) => n.id.startsWith("needed:")).map((n) => n.type === "course" && n.data.label)).toEqual([
      "ITSC 3155",
      "ITSC 3160",
    ]);
  });
});
