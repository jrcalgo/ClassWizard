import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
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

const recommendation = {
  catalog: "Undergraduate 2026-2027",
  occupations: [{ soc_code: "15-1252.00", title: "Software Developers" }],
  recommendations: [
    { code: "ITSC 4155", title: "Software Development Projects", credits: 3, score: 0.9, score_by_occupation: { "15-1252.00": 0.9 } },
    { code: "ITSC 3155", title: "Software Engineering", credits: 3, score: 0.8, score_by_occupation: { "15-1252.00": 0.8 } },
  ],
  unmatched: [],
} as unknown as RecommendResponse;

const details: PlanDetails = {
  session_id: SESSION,
  sequence: {
    credit_limit: 12,
    summer_limit: 9,
    terms: [
      { term: "Summer 2027", credits: 3, courses: [{ code: "ITSC 3155", title: "Software Engineering", credits: 3, credit_label: "3", after: [] }] },
      { term: "Fall 2027", credits: 3, courses: [{ code: "ITSC 4155", title: "Software Development Projects", credits: 3, credit_label: "3", after: ["ITSC 3155"] }] },
    ],
    unscheduled: [],
    not_in_catalog: [],
    skipped: [],
    checks: [{ code: "ITSC 4155", needs: [["ITIS 3300", "ITIS 3310"]] }],
  },
  skill_gaps: {
    available: true,
    skills_considered: 20,
    skills_covered: 4,
    courses_counted: ["ITSC 1212", "ITSC 2214"],
    courses_without_syllabus: ["MATH 1241"],
    gaps: [
      {
        skill: "Systems Analysis", kind: "skill", importance: 3.6, level: 4.1, careers: ["Software Developers"],
        target: "Intermediate", courses_needed: 2, current: "Introduced", covered_by: ["ITSC 2214"],
        course: { code: "ITSC 3155", title: "Software Engineering", source: "recommended", concept: "requirements analysis" },
      },
      {
        skill: "Speaking", kind: "skill", importance: 3.5, level: 3.7, careers: ["Software Developers"],
        target: "Intermediate", courses_needed: 2, current: "Not covered yet", covered_by: [], course: null,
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

function setPlan(needsAudit = false) {
  usePlanStore.setState({
    sessionId: needsAudit ? null : SESSION,
    audit: needsAudit ? null : audit,
    plan: {
      prefs: {
        filename: "audit.pdf",
        careers: [{ soc_code: "15-1252.00", title: "Software Developers" }],
        credits: 12,
        include_summer: true,
        priority: "Finish sooner",
      },
      recommendation,
      recommendError: null,
      searchId: null,
      needsAudit,
    },
  });
}

describe("Sequence and Skill gaps tabs", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("builds the sequence from /plan with the plan's courses and preferences", async () => {
    setPlan();
    const fetchSpy = renderPanel(async () => json(details));
    await userEvent.click(screen.getByRole("tab", { name: "Sequence" }));
    const fall = await screen.findByRole("article", { name: "Fall 2027" });
    expect(within(fall).getByText("After ITSC 3155")).toBeInTheDocument();
    expect(screen.getByText(/at most 12 credits a term \(9 in summer\)/)).toBeInTheDocument();
    expect(screen.getByText(/needs one of ITIS 3300, ITIS 3310/)).toBeInTheDocument();
    expect(screen.queryByText(/sample/i)).not.toBeInTheDocument();

    const [url, init] = fetchSpy.mock.calls[0];
    expect(url).toBe("/api/plan");
    expect(JSON.parse(String(init?.body))).toEqual({
      session_id: SESSION,
      soc_codes: ["15-1252.00"],
      course_codes: ["ITSC 4155", "ITSC 3155"],
      credits: 12,
      include_summer: true,
      priority: "Finish sooner",
    });
  });

  it("lists skill gaps with the course that closes each one", async () => {
    setPlan();
    renderPanel(async () => json(details));
    await userEvent.click(screen.getByRole("tab", { name: "Skill gaps" }));
    expect(await screen.findByText("Systems Analysis")).toBeInTheDocument();
    expect(screen.getByText("Introduced → Intermediate")).toBeInTheDocument();
    const gap = screen.getByText("Systems Analysis").closest("li") as HTMLElement;
    expect(within(gap).getByText("Recommended")).toBeInTheDocument();
    expect(screen.getByText(/syllabus covers “requirements analysis”/)).toBeInTheDocument();
    expect(screen.getByText("No catalog course matches this skill closely.")).toBeInTheDocument();
    expect(screen.getByText(/cover 4 of the 20 important skills/)).toBeInTheDocument();
    expect(screen.getByText(/MATH 1241 has no syllabus on file/)).toBeInTheDocument();
  });

  it("waits for the PDF on a reopened search and calls nothing", async () => {
    setPlan(true);
    const fetchSpy = renderPanel(async () => json(details));
    await userEvent.click(screen.getByRole("tab", { name: "Sequence" }));
    expect(screen.getByText("Upload your DegreeWorks PDF again to build the sequence.")).toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("shows the server's reason when the plan cannot be built", async () => {
    setPlan();
    renderPanel(async () => json({ detail: "audit not found" }, 404));
    await userEvent.click(screen.getByRole("tab", { name: "Skill gaps" }));
    // usePlanDetails retries once before giving up.
    expect(await screen.findByText(/The skill gaps could not be built/, undefined, { timeout: 4000 })).toHaveTextContent(
      "The skill gaps could not be built. audit not found",
    );
  });
});
