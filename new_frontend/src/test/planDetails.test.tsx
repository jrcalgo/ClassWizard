import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";

import { keys } from "@/api/queries";
import type { PlanDetails, RecommendResponse } from "@/api/types";
import { ResultsPanel } from "@/features/results/ResultsPanel";
import { usePlanStore } from "@/state/planStore";

import { audit } from "./fixtures";

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const SESSION = "a".repeat(32);

const SWE = { soc_code: "15-1252.00", title: "Software Developers" };
const DS = { soc_code: "15-2051.00", title: "Data Scientists" };

const recommendation = {
  catalog: "Undergraduate 2026-2027",
  occupations: [SWE, DS],
  recommendations: [
    { code: "ITSC 4155", title: "Software Development Projects", credits: 3, score: 0.9, score_by_occupation: { [SWE.soc_code]: 0.9, [DS.soc_code]: 0.3 } },
    { code: "ITSC 3155", title: "Software Engineering", credits: 3, score: 0.8, score_by_occupation: { [SWE.soc_code]: 0.8, [DS.soc_code]: 0.2 } },
    { code: "STAT 3110", title: "Regression", credits: 3, score: 0.85, score_by_occupation: { [SWE.soc_code]: 0.1, [DS.soc_code]: 0.85 } },
  ],
  roles: [
    { ...SWE, courses: ["ITSC 4155", "ITSC 3155"] },
    { ...DS, courses: ["STAT 3110"] },
  ],
  unmatched: [],
} as unknown as RecommendResponse;

const details: PlanDetails = {
  session_id: SESSION,
  sequence: {
    credit_limit: 12,
    summer_limit: 9,
    terms: [
      { term: "Summer 2027", credits: 3, courses: [{ code: "ITSC 3155", title: "Software Engineering", credits: 3, credit_label: "3", after: [], satisfied_by: ["ITSC 2214"] }] },
      { term: "Fall 2027", credits: 3, courses: [{ code: "ITSC 4155", title: "Software Development Projects", credits: 3, credit_label: "3", after: ["ITSC 3155"], satisfied_by: [] }] },
    ],
    unscheduled: [],
    not_in_catalog: [],
    skipped: [],
    checks: [{ code: "ITSC 4155", needs: [["ITIS 3300", "ITIS 3310"]] }],
  },
  picks: [
    { code: "ITSC 3155", credits: 3, reason: "required", rule: "Software Engineering", closes: ["Systems Analysis"] },
    { code: "ITSC 4155", credits: 3, reason: "rule", rule: "Major Elective", closes: [] },
    { code: "STAT 3110", credits: 3, reason: "free_elective", rule: null, closes: ["Mathematics"] },
  ],
  credits: { remaining: 56, planned: 9, open: 47 },
  unfilled: [{ block: "Capstone", text: "1 Class in ITSC 4990", still: 1, unit: "classes", reason: "no eligible course in the catalog" }],
  unreadable: [],
  skill_gaps: {
    available: true,
    skills_considered: 20,
    skills_covered: 4,
    courses_counted: ["ITSC 1212", "ITSC 2214"],
    courses_without_syllabus: ["MATH 1241"],
    missing: [
      {
        skill: "Speaking", kind: "skill", importance: 3.5, level: 3.7, careers: ["Software Developers"],
        target: "Intermediate", courses_needed: 2, current: "Introduced", covered_by: ["ITSC 2214"], planned_by: [],
        swap: { code: "COMM 1101", title: "Public Speaking", concept: "speaking", replaces: "ITSC 4155", rule: "Major Elective" },
      },
      {
        skill: "Negotiation", kind: "skill", importance: 3.1, level: 2.0, careers: ["Software Developers"],
        target: "Basic", courses_needed: 1, current: "Not covered yet", covered_by: [], planned_by: [], swap: null,
      },
    ],
    covered_by_plan: [
      {
        skill: "Systems Analysis", kind: "skill", importance: 3.6, level: 4.1, careers: ["Software Developers"],
        target: "Intermediate", courses_needed: 2, current: "Practiced", covered_by: ["ITSC 2214"], planned_by: ["ITSC 3155"],
      },
    ],
    already_covered: [
      {
        skill: "Programming", kind: "skill", importance: 4.2, level: 4.8, careers: ["Software Developers"],
        target: "Advanced", courses_needed: 3, current: "Strong", covered_by: ["ITSC 1212", "ITSC 1213", "ITSC 2214"], planned_by: [],
      },
    ],
  },
};

function renderPanel(fetchImpl: (url: string, init?: RequestInit) => Promise<Response>) {
  const fetchSpy = vi.fn(fetchImpl);
  vi.stubGlobal("fetch", fetchSpy);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  qc.setQueryData(keys.conceptCourses, { courses: [] });
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
  render(<ResultsPanel />, { wrapper });
  return fetchSpy;
}

function setPlan({ needsAudit = false, careers = [SWE, DS] } = {}) {
  usePlanStore.getState().setPlan({
    prefs: { filename: "audit.pdf", careers, credits: 12, include_summer: true, priority: "Finish sooner" },
    recommendation: { ...recommendation, roles: recommendation.roles?.filter((r) => careers.includes(r.soc_code === SWE.soc_code ? SWE : DS)) },
    recommendError: null,
    searchId: null,
    needsAudit,
  });
  usePlanStore.setState({ sessionId: needsAudit ? null : SESSION, audit: needsAudit ? null : audit, resultsTab: "recommended" });
}

const bodies = (spy: ReturnType<typeof vi.fn>) =>
  spy.mock.calls.filter(([url]) => url === "/api/plan").map(([, init]) => JSON.parse(String((init as RequestInit).body)));

describe("Results grouped by role", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("asks /plan once per role and once for all roles combined", async () => {
    setPlan();
    const spy = renderPanel(async () => json(details));
    await userEvent.click(screen.getByRole("tab", { name: "Sequence" }));
    await screen.findByRole("button", { name: /All roles combined/ });
    const sent = bodies(spy).map((b) => [b.soc_codes, b.course_codes]);
    expect(sent).toEqual(
      expect.arrayContaining([
        [[SWE.soc_code], ["ITSC 4155", "ITSC 3155"]],
        [[DS.soc_code], ["STAT 3110"]],
        [[SWE.soc_code, DS.soc_code], ["ITSC 4155", "ITSC 3155", "STAT 3110"]],
      ]),
    );
    expect(bodies(spy)[0]).toMatchObject({ session_id: SESSION, credits: 12, include_summer: true, priority: "Finish sooner" });
  });

  it("starts with every role collapsed when there are several, and opens one on click", async () => {
    setPlan();
    renderPanel(async () => json(details));
    await userEvent.click(screen.getByRole("tab", { name: "Sequence" }));
    const trigger = await screen.findByRole("button", { name: /Software Developers · 2 courses/ });
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByRole("button", { name: /Data Scientists · 1 course/ })).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(trigger);
    const fall = await screen.findByRole("article", { name: "Fall 2027" });
    expect(within(fall).getByText("After ITSC 3155")).toBeInTheDocument();
    expect(screen.getByText(/needs one of ITIS 3300, ITIS 3310/)).toBeInTheDocument();
  });

  it("groups each career's plan by why each course is in it", async () => {
    setPlan({ careers: [SWE] });
    renderPanel(async () => json(details));
    const group = await screen.findByRole("region", { name: /Software Developers/ });
    await waitFor(() => expect(group).toHaveTextContent("56 cr remaining · 9 cr planned · 47 cr open"));
    const required = within(group).getByRole("region", { name: "Required" });
    expect(within(required).getByText("ITSC 3155")).toBeInTheDocument();
    expect(required).toHaveTextContent("Software Engineering · Closes Systems Analysis");
    const choices = within(group).getByRole("region", { name: "Requirement choices" });
    expect(choices).toHaveTextContent("Major Elective · Closes no new skill gap");
    const check = within(group).getByRole("region", { name: "Requirements to check" });
    expect(check).toHaveTextContent("Capstone: 1 Class in ITSC 4990 (no eligible course in the catalog)");
  });

  it("lists courses the plan left out instead of hiding them", async () => {
    setPlan();
    renderPanel(async () => json({ ...details, picks: details.picks.filter((p) => p.code !== "STAT 3110") }));
    await userEvent.click(screen.getByRole("button", { name: /Data Scientists · 1 course/ }));
    const group = await screen.findByRole("region", { name: /Data Scientists/ });
    const left = await waitFor(() => within(group).getByRole("region", { name: "Left out of the plan" }));
    expect(within(left).getByText("STAT 3110")).toBeInTheDocument();
  });

  it("shows missing, plan-covered and already-covered skills, with swaps, and the only role open", async () => {
    setPlan({ careers: [SWE] });
    const spy = renderPanel(async () => json(details));
    await userEvent.click(screen.getByRole("tab", { name: "Skill gaps" }));
    const missing = await screen.findByRole("region", { name: "Still missing" });
    expect(missing).toHaveTextContent("Speaking");
    expect(missing).toHaveTextContent("Take COMM 1101 Public Speaking instead of ITSC 4155 (Major Elective)");
    expect(missing).toHaveTextContent("No course that fits your degree and remaining credits covers it.");
    const byPlan = screen.getByRole("region", { name: "Covered by recommended courses" });
    expect(byPlan).toHaveTextContent("Systems Analysis");
    expect(byPlan).toHaveTextContent("By ITSC 3155 with your ITSC 2214");
    const already = screen.getByRole("region", { name: "Already covered by your courses" });
    expect(already).toHaveTextContent("By ITSC 1212, ITSC 1213, ITSC 2214");
    expect(screen.getByText(/MATH 1241 has no syllabus on file/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /All roles combined/ })).not.toBeInTheDocument();
    expect(bodies(spy)).toHaveLength(1);
  });

  it("opens the Skill gaps tab on a career when asked from its graph box", async () => {
    setPlan();
    renderPanel(async () => json(details));
    act(() => usePlanStore.getState().showSkillGaps(DS.soc_code));
    expect(screen.getByRole("tab", { name: "Skill gaps" })).toHaveAttribute("aria-selected", "true");
    expect(await screen.findByRole("button", { name: /Data Scientists · \d+ missing|Data Scientists · …/ })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    expect(screen.getByRole("button", { name: /Software Developers/ })).toHaveAttribute("aria-expanded", "false");
  });

  it("waits for the PDF on a reopened search and calls nothing", async () => {
    setPlan({ needsAudit: true, careers: [SWE] });
    const spy = renderPanel(async () => json(details));
    await userEvent.click(screen.getByRole("tab", { name: "Sequence" }));
    expect(screen.getByText("Upload your DegreeWorks PDF again to build the sequence.")).toBeInTheDocument();
    expect(spy).not.toHaveBeenCalled();
  });

  it("shows the server's reason when a role's plan cannot be built", async () => {
    setPlan({ careers: [SWE] });
    renderPanel(async () => json({ detail: "audit not found" }, 404));
    await userEvent.click(screen.getByRole("tab", { name: "Skill gaps" }));
    // usePlanGroups retries once before giving up.
    expect(await screen.findByText(/The skill gaps could not be built/, undefined, { timeout: 4000 })).toHaveTextContent(
      "The skill gaps could not be built. audit not found",
    );
  });
});
