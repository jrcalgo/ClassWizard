import type { Audit, PlanCourse, PlanDetails, Recommendation, RecommendResponse } from "@/api/types";
import {
  boxId,
  buildSkillGraph,
  currentId,
  neededId,
  roleId,
  type GraphNode,
  type PlanStatus,
  type RoleInput,
} from "@/features/graph/buildSkillGraph";
import { roleSets } from "@/lib/plan";

import { audit } from "./fixtures";

const SWE = "15-1252.00";
const DS = "15-2051.00";
const careers = [
  { soc_code: SWE, title: "Software Developers" },
  { soc_code: DS, title: "Data Scientists" },
];

function rec(code: string, swe: number, ds: number, prereqs: string[] = []): Recommendation {
  return {
    code,
    title: `Title ${code}`,
    credits: 3,
    requirement_blocks: [],
    score: Math.max(swe, ds),
    score_by_occupation: { [SWE]: swe, [DS]: ds },
    prerequisites: prereqs.map((p) => ({ code: p, met: true })),
  };
}

const result = {
  occupations: careers,
  unmatched: [],
  recommendations: [
    rec("ITSC 3155", 4.5, 1, ["ITSC 2214"]),
    rec("ITSC 4155", 4.2, 1.5, ["ITSC 2214", "ITSC 3155"]),
    rec("ITSC 3160", 2, 4.8, ["ITSC 1212"]),
    rec("STAT 3110", 1, 4.1),
  ],
  roles: [
    { soc_code: SWE, title: "Software Developers", courses: ["ITSC 3155", "ITSC 4155", "ITSC 3160"] },
    { soc_code: DS, title: "Data Scientists", courses: ["ITSC 3160", "STAT 3110", "ITSC 4155"] },
  ],
} as unknown as RecommendResponse;

const taken: Audit = {
  ...audit,
  courses_completed: [{ code: "ITSC 1212", title: "CS I" }, { code: "ITSC 2214", title: "Data Structures" }],
  courses_in_progress: [{ code: "ITSC 2175", title: "Logic" }],
  courses_preregistered: [{ code: "MATH 1241", title: "Calculus I" }],
};

const course = (code: string, after: string[] = [], satisfied_by: string[] = []): PlanCourse => ({
  code,
  title: `Title ${code}`,
  credits: 3,
  credit_label: "3",
  after,
  satisfied_by,
});

/** SWE's sequence: 3155 + 3160 in Summer, 4155 (after 3155) in Fall. */
const swePlan: PlanDetails = {
  session_id: "s",
  sequence: {
    credit_limit: 12,
    summer_limit: 9,
    terms: [
      { term: "Summer 2027", credits: 6, courses: [course("ITSC 3155", [], ["ITSC 2214"]), course("ITSC 3160", [], ["ITSC 1212"])] },
      { term: "Fall 2027", credits: 3, courses: [course("ITSC 4155", ["ITSC 3155"], ["ITSC 2214", "ITSC 1212"])] },
    ],
    unscheduled: [],
    not_in_catalog: [],
    skipped: [],
    checks: [],
  },
  picks: [
    { code: "ITSC 3155", credits: 3, reason: "required", rule: "Software Engineering", closes: [] },
    { code: "ITSC 3160", credits: 3, reason: "rule", rule: "Databases", closes: ["Programming", "Writing"] },
    { code: "ITSC 4155", credits: 3, reason: "free_elective", rule: null, closes: ["Systems Analysis"] },
  ],
  credits: { remaining: 56, planned: 9, open: 47 },
  unfilled: [],
  unreadable: [],
  skill_gaps: {
    available: true,
    missing: [],
    covered_by_plan: [],
    already_covered: [],
    skills_considered: 20,
    skills_covered: 4,
    courses_counted: [],
    courses_without_syllabus: [],
  },
};

function inputs(
  statuses: Partial<Record<string, PlanStatus>> = {},
  plans: Partial<Record<string, PlanDetails>> = {},
  terms: Partial<Record<string, number>> = {},
): RoleInput[] {
  return roleSets(result, careers).map((role) => ({
    role,
    shown: role.rows,
    plan: plans[role.soc_code],
    status: statuses[role.soc_code] ?? (plans[role.soc_code] ? "ready" : "loading"),
    terms: terms[role.soc_code],
  }));
}

const ids = (nodes: GraphNode[]) => nodes.map((n) => n.id);
const node = (nodes: GraphNode[], id: string) => nodes.find((n) => n.id === id);

describe("roleSets", () => {
  it("uses the server's per-role order", () => {
    const roles = roleSets(result, careers);
    expect(roles.map((r) => [r.title, r.rows.map((x) => x.code)])).toEqual([
      ["Software Developers", ["ITSC 3155", "ITSC 4155", "ITSC 3160"]],
      ["Data Scientists", ["ITSC 3160", "STAT 3110", "ITSC 4155"]],
    ]);
  });

  it("re-ranks by each career's score for searches saved before per-role ranking", () => {
    const old = { ...result, roles: undefined } as RecommendResponse;
    const [swe, ds] = roleSets(old, careers);
    expect(swe.rows.map((r) => r.code)).toEqual(["ITSC 3155", "ITSC 4155", "ITSC 3160", "STAT 3110"]);
    expect(ds.rows.map((r) => r.code)).toEqual(["ITSC 3160", "STAT 3110", "ITSC 4155", "ITSC 3155"]);
  });
});

describe("buildSkillGraph", () => {
  it("puts the taken courses that lead to the most recommendations on the left, and one node per role", () => {
    const graph = buildSkillGraph(inputs(), taken, []);
    expect(graph.sample).toBe(false);
    const left = graph.nodes.filter((n) => n.position.x === 0);
    // Catalog links (no sequence yet): ITSC 2214 leads to 3155 and 4155, ITSC 1212 to 3160.
    // ITSC 2175 and MATH 1241 lead nowhere, so they are left out.
    expect(left.map((n) => [n.id, n.type === "course" && n.data.detail])).toEqual([
      [currentId("ITSC 2214"), "Completed · prerequisite for 2"],
      [currentId("ITSC 1212"), "Completed · prerequisite for 1"],
    ]);
    expect(ids(graph.nodes)).toEqual(expect.arrayContaining([roleId(SWE), roleId(DS)]));
    expect(graph.nodes.some((n) => n.type === "roleBox")).toBe(false);
    expect(graph.edges).toEqual([]); // no links until a role is expanded
  });

  it("counts parsed requirements across every role, so the column stays put when roles change", () => {
    // SWE's sequence: ITSC 1212 meets 3160 and 4155, ITSC 2214 meets 3155 and 4155.
    const graph = buildSkillGraph(inputs({}, { [SWE]: swePlan }), taken, [DS]);
    const left = graph.nodes.filter((n) => n.position.x === 0).map((n) => n.id);
    expect(left).toEqual([currentId("ITSC 1212"), currentId("ITSC 2214")]);
  });

  it("shows a few taken courses when none leads to a recommendation, and caps the column", () => {
    const none = inputs().map((i) => ({ ...i, shown: i.shown.map((r) => ({ ...r, prerequisites: [] })) }));
    const fallback = buildSkillGraph(none, taken, []).nodes.filter((n) => n.position.x === 0);
    expect(fallback.map((n) => n.type === "course" && n.data.detail)).toEqual(["Completed", "Completed", "In progress", "Registered"]);

    const many: Audit = { ...taken, courses_completed: Array.from({ length: 12 }, (_, i) => ({ code: `ITSC 1${i}00` })) };
    const linked = inputs().map((i) => ({
      ...i,
      shown: i.shown.map((r) => ({ ...r, prerequisites: many.courses_completed.map((c) => ({ code: c.code })) })),
    }));
    expect(buildSkillGraph(linked, many, []).nodes.filter((n) => n.position.x === 0)).toHaveLength(8);
  });

  it("summarises a collapsed role from its plan", () => {
    const graph = buildSkillGraph(inputs({}, { [SWE]: swePlan }), taken, []);
    const swe = node(graph.nodes, roleId(SWE));
    expect(swe?.type === "role" && swe.data).toMatchObject({
      courses: "3 courses · 9 of 56 cr remaining",
      terms: "2 terms",
      skills: "Plan covers 4 of 20 key skills",
    });
    const ds = node(graph.nodes, roleId(DS));
    expect(ds?.type === "role" && ds.data.terms).toBe("…");
  });

  it("expands one role into a box with a term timeline from its sequence", () => {
    const graph = buildSkillGraph(inputs({}, { [SWE]: swePlan }), taken, [SWE]);
    expect(node(graph.nodes, roleId(SWE))).toBeUndefined();
    expect(node(graph.nodes, roleId(DS))?.type).toBe("role");
    const box = node(graph.nodes, boxId(SWE));
    expect(box?.type === "roleBox" && box.data.label).toBe("Software Developers");

    const markers = graph.nodes.filter((n) => n.type === "term");
    expect(markers.map((n) => n.type === "term" && n.data.label)).toEqual(["Summer 2027 · 6 cr", "Fall 2027 · 3 cr"]);
    expect(markers.every((m) => m.parentId === boxId(SWE))).toBe(true);

    const x = (code: string) => node(graph.nodes, neededId(SWE, code))?.position.x ?? -1;
    expect(x("ITSC 3155")).toBe(x("ITSC 3160")); // same term
    expect(x("ITSC 4155")).toBeGreaterThan(x("ITSC 3155")); // later term, to the right
    expect(markers[1].position.x).toBe(x("ITSC 4155"));
    // React Flow needs parents before children.
    expect(graph.nodes.findIndex((n) => n.id === boxId(SWE))).toBeLessThan(
      graph.nodes.findIndex((n) => n.parentId === boxId(SWE)),
    );
  });

  it("draws parsed prerequisite lines: every satisfying taken course, and the planned course waited on", () => {
    const graph = buildSkillGraph(inputs({}, { [SWE]: swePlan }), taken, [SWE]);
    const lines = graph.edges.map((e) => [e.kind, e.source, e.target]);
    expect(lines).toEqual(
      expect.arrayContaining([
        ["prerequisite", currentId("ITSC 2214"), neededId(SWE, "ITSC 3155")],
        ["prerequisite", currentId("ITSC 1212"), neededId(SWE, "ITSC 3160")],
        ["prerequisite", currentId("ITSC 2214"), neededId(SWE, "ITSC 4155")],
        ["prerequisite", currentId("ITSC 1212"), neededId(SWE, "ITSC 4155")],
        ["inner", neededId(SWE, "ITSC 3155"), neededId(SWE, "ITSC 4155")],
      ]),
    );
    expect(lines).toHaveLength(5);
  });

  it("puts shown courses the sequence did not place in a Not scheduled column", () => {
    const partial = {
      ...swePlan,
      sequence: { ...swePlan.sequence, terms: swePlan.sequence.terms.slice(0, 1), unscheduled: ["ITSC 4155"] },
    };
    const graph = buildSkillGraph(inputs({}, { [SWE]: partial }), taken, [SWE]);
    const markers = graph.nodes.filter((n) => n.type === "term").map((n) => n.type === "term" && n.data.label);
    expect(markers).toEqual(["Summer 2027 · 6 cr", "Not scheduled"]);
  });

  it("falls back to catalog links in one ranked column while the sequence is not available", () => {
    const graph = buildSkillGraph(inputs({ [SWE]: "needs-audit" }), taken, [SWE]);
    const markers = graph.nodes.filter((n) => n.type === "term");
    expect(markers.map((n) => n.type === "term" && [n.data.label, n.data.pending])).toEqual([
      ["Upload your audit to plan terms", true],
    ]);
    const xs = new Set(graph.nodes.filter((n) => n.id.startsWith(`needed:${SWE}`)).map((n) => n.position.x));
    expect(xs.size).toBe(1);
    expect(graph.edges.map((e) => [e.kind, e.source, e.target])).toEqual(
      expect.arrayContaining([
        ["prerequisite-fallback", currentId("ITSC 2214"), neededId(SWE, "ITSC 3155")],
        ["inner-fallback", neededId(SWE, "ITSC 3155"), neededId(SWE, "ITSC 4155")],
        ["prerequisite-fallback", currentId("ITSC 1212"), neededId(SWE, "ITSC 3160")],
      ]),
    );
  });

  it("shows the first N terms and a marker for the rest", () => {
    const one = buildSkillGraph(inputs({}, { [SWE]: swePlan }, { [SWE]: 1 }), taken, [SWE]);
    const markers = one.nodes.filter((n) => n.type === "term").map((n) => n.type === "term" && [n.data.label, n.data.pending]);
    expect(markers).toEqual([["Summer 2027 · 6 cr", undefined], ["+1 more term", true]]);
    // Courses in hidden terms are not drawn, and neither are their lines.
    expect(one.nodes.filter((n) => n.id.startsWith(`needed:${SWE}`)).map((n) => n.id)).toEqual([
      neededId(SWE, "ITSC 3155"),
      neededId(SWE, "ITSC 3160"),
    ]);
    expect(one.edges.some((e) => e.target === neededId(SWE, "ITSC 4155"))).toBe(false);
    const box = node(one.nodes, boxId(SWE));
    expect(box?.type === "roleBox" && [box.data.terms, box.data.termTotal]).toEqual([1, 2]);
    // The default of 3 shows both terms, with no marker.
    const all = buildSkillGraph(inputs({}, { [SWE]: swePlan }), taken, [SWE]);
    expect(all.nodes.filter((n) => n.type === "term")).toHaveLength(2);
  });

  it("labels each course with why it is in the plan", () => {
    const graph = buildSkillGraph(inputs({}, { [SWE]: swePlan }), taken, [SWE]);
    const detail = (code: string) => {
      const n = node(graph.nodes, neededId(SWE, code));
      return n?.type === "course" ? n.data.detail : undefined;
    };
    expect(detail("ITSC 3155")).toBe("Software Engineering · 3 cr");
    expect(detail("ITSC 3160")).toBe("Databases · closes Programming, Writing");
    expect(detail("ITSC 4155")).toBe("Free elective · closes Systems Analysis");
    // Before the plan is in: credits only.
    const loading = buildSkillGraph(inputs({ [SWE]: "loading" }), taken, [SWE]);
    const n = node(loading.nodes, neededId(SWE, "ITSC 3155"));
    expect(n?.type === "course" && n.data.detail).toBe("3 cr");
  });

  it("stacks roles below an expanded box without overlap", () => {
    const graph = buildSkillGraph(inputs({}, { [SWE]: swePlan }), taken, [SWE]);
    const box = node(graph.nodes, boxId(SWE))!;
    const ds = node(graph.nodes, roleId(DS))!;
    expect(ds.position.y).toBeGreaterThanOrEqual(box.position.y + box.height);
  });

  it("opens several roles at once, each box with its own timeline and lines, stacked without overlap", () => {
    const dsPlan: PlanDetails = {
      ...swePlan,
      sequence: {
        ...swePlan.sequence,
        terms: [{ term: "Summer 2027", credits: 9, courses: [course("ITSC 3160", [], ["ITSC 1212"]), course("STAT 3110"), course("ITSC 4155", [], ["ITSC 2214"])] }],
      },
    };
    const graph = buildSkillGraph(inputs({}, { [SWE]: swePlan, [DS]: dsPlan }), taken, [SWE, DS]);
    const swe = node(graph.nodes, boxId(SWE))!;
    const ds = node(graph.nodes, boxId(DS))!;
    expect(graph.nodes.some((n) => n.type === "role")).toBe(false);
    expect(ds.position.y).toBeGreaterThanOrEqual(swe.position.y + swe.height);
    expect(graph.nodes.filter((n) => n.type === "term" && n.parentId === boxId(DS)).map((n) => n.type === "term" && n.data.label)).toEqual([
      "Summer 2027 · 9 cr",
    ]);
    // One taken course feeds both boxes.
    const from2214 = graph.edges.filter((e) => e.source === currentId("ITSC 2214")).map((e) => e.target);
    expect(from2214).toEqual(expect.arrayContaining([neededId(SWE, "ITSC 4155"), neededId(DS, "ITSC 4155")]));
  });

  it("centres the current courses against the roles column, open or closed", () => {
    const centre = (nodes: GraphNode[]) => {
      const top = Math.min(...nodes.map((n) => n.position.y));
      const bottom = Math.max(...nodes.map((n) => n.position.y + n.height));
      return (top + bottom) / 2;
    };
    for (const expanded of [[], [SWE], [SWE, DS]]) {
      const graph = buildSkillGraph(inputs({}, { [SWE]: swePlan }), taken, expanded);
      const left = graph.nodes.filter((n) => n.id.startsWith("current:"));
      const right = graph.nodes.filter((n) => !n.parentId && !n.id.startsWith("current:"));
      expect(centre(left)).toBeCloseTo(centre(right), 5);
    }
    // A left column taller than the roles moves the roles down instead.
    const many: Audit = { ...taken, courses_completed: Array.from({ length: 8 }, (_, i) => ({ code: `ITSC 1${i}00` })) };
    const linked = inputs().map((i) => ({
      ...i,
      shown: i.shown.map((r) => ({ ...r, prerequisites: many.courses_completed.map((c) => ({ code: c.code })) })),
    }));
    const tall = buildSkillGraph(linked, many, []);
    expect(Math.min(...tall.nodes.filter((n) => n.id.startsWith("current:")).map((n) => n.position.y))).toBe(0);
    expect(Math.min(...tall.nodes.filter((n) => n.id.startsWith("role:")).map((n) => n.position.y))).toBeGreaterThan(0);
  });

  it("falls back to a labelled sample without recommendations", () => {
    const empty = { ...result, recommendations: [], roles: [] } as unknown as RecommendResponse;
    const roles = roleSets(empty, careers).map((role) => ({ role, shown: [], plan: undefined, status: "loading" as const }));
    const graph = buildSkillGraph(roles, taken, []);
    expect(graph.sample).toBe(true);
    expect(graph.nodes.some((n) => n.type === "role" && n.data.sample)).toBe(true);
  });
});
