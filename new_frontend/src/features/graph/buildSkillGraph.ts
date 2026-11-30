// The skill graph: the current courses that lead to the most recommendations in
// a column on the left, and one node per
// chosen career ("role") beside them. Any number of roles expand into titled
// boxes that lay their recommended courses out on a term-by-term timeline taken
// from that role's sequence (POST /plan). Prerequisite lines run from current
// courses into the box and between the box's courses, from the parsed
// requirements; without a sequence they fall back to the catalog links.
// Pure: positions are computed here so the layout is testable.
import type { Audit, PlanDetails, PlanPick, Recommendation } from "@/api/types";
import { DEFAULT_TERMS, SAMPLE_CURRENT, SAMPLE_NEEDED, type Role } from "@/lib/plan";

// ---- layout (px)

export const CARD_W = 220;
export const CARD_H = 72;
export const ROW_STEP = 88; // course cards, top to bottom
export const ROLE_X = 340; // the roles column
export const ROLE_H = 96; // a collapsed role node
export const ROLE_GAP = 20;
export const BOX_PAD = 16;
export const BOX_HEADER = 48; // title and controls
export const TIMELINE_H = 44; // the term markers' row
export const COL_STEP = CARD_W + 48; // one timeline column
export const BOX_MIN_W = 600; // title, Skill gaps, Semesters −/+ and collapse
export const MAX_LEFT = 8; // current courses shown: the ones leading to the most recommendations
export const FALLBACK_LEFT = 5; // shown when none of them leads to a recommendation

// ---- graph model

export type PlanStatus = "ready" | "loading" | "error" | "needs-audit";

export interface RoleInput {
  role: Role;
  shown: Recommendation[];
  plan: PlanDetails | undefined;
  status: PlanStatus;
  /** Terms shown in the box before "+N more terms" (DEFAULT_TERMS when absent). */
  terms?: number;
}

export interface CourseData extends Record<string, unknown> {
  kind: "current" | "needed";
  code: string;
  label: string;
  subtitle?: string;
  detail?: string;
}

export interface RoleData extends Record<string, unknown> {
  soc: string;
  label: string;
  courses: string;
  terms: string;
  skills: string;
  sample?: boolean;
}

export interface RoleBoxData extends Record<string, unknown> {
  soc: string;
  label: string;
  /** Terms shown, and the plan's term count (0 until the sequence is in). */
  terms: number;
  termTotal: number;
  /** The timeline line, relative to the box: from the first to the last marker. */
  timeline: { y: number; x1: number; x2: number };
  sample?: boolean;
}

export interface TermData extends Record<string, unknown> {
  label: string;
  /** A status column ("Planning terms…") rather than a real term. */
  pending?: boolean;
}

interface BaseNode {
  id: string;
  position: { x: number; y: number };
  width: number;
  height: number;
  parentId?: string;
}

export type GraphNode =
  | (BaseNode & { type: "course"; data: CourseData })
  | (BaseNode & { type: "role"; data: RoleData })
  | (BaseNode & { type: "roleBox"; data: RoleBoxData })
  | (BaseNode & { type: "term"; data: TermData });

export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  /** prerequisite: current -> box course; inner: box course -> box course; *fallback: unparsed catalog links. */
  kind: "prerequisite" | "inner" | "prerequisite-fallback" | "inner-fallback";
}

export interface SkillGraph {
  nodes: GraphNode[];
  edges: GraphEdge[];
  sample: boolean;
}

export const currentId = (code: string) => `current:${code}`;
export const roleId = (soc: string) => `role:${soc}`;
export const boxId = (soc: string) => `box:${soc}`;
export const neededId = (soc: string, code: string) => `needed:${soc}:${code}`;

const STATUS_COLUMN: Record<Exclude<PlanStatus, "ready">, string> = {
  loading: "Planning terms…",
  error: "Terms unavailable",
  "needs-audit": "Upload your audit to plan terms",
};

interface Column {
  label: string;
  pending?: boolean;
  codes: string[];
}

/** The box's timeline: one column per planned term, then anything not scheduled. */
/**
 * The box's timeline: the first `terms` planned terms, a "+N more terms" marker
 * when the plan runs longer, and any course the sequence could not place.
 */
export function timelineColumns(input: RoleInput): Column[] {
  const shownCodes = input.shown.map((r) => r.code);
  if (input.status !== "ready" || !input.plan) {
    return [{ label: STATUS_COLUMN[input.status === "ready" ? "loading" : input.status], pending: true, codes: shownCodes }];
  }
  const all = input.plan.sequence.terms
    .map((term) => ({
      label: `${term.term} · ${term.credits} cr`,
      codes: term.courses.map((c) => c.code).filter((code) => shownCodes.includes(code)),
    }))
    .filter((c) => c.codes.length);
  const limit = Math.max(1, input.terms ?? DEFAULT_TERMS);
  const columns: Column[] = all.slice(0, limit);
  const hidden = all.slice(limit);
  if (hidden.length) {
    columns.push({ label: `+${hidden.length} more term${hidden.length === 1 ? "" : "s"}`, pending: true, codes: [] });
  }
  const placed = new Set(all.flatMap((c) => c.codes));
  const rest = shownCodes.filter((code) => !placed.has(code));
  if (rest.length) columns.push({ label: "Not scheduled", codes: rest });
  return columns;
}

/** Why a course is in the plan, for its card: "Major Elective · closes Programming, Writing". */
export function pickReason(pick: PlanPick | undefined, credits: number | string | undefined): string {
  const cr = credits != null ? `${credits} cr` : "";
  if (!pick) return cr;
  const closes = pick.closes.length ? ` · closes ${pick.closes.join(", ")}` : "";
  if (pick.reason === "prerequisite") return `Prerequisite for ${pick.for ?? "a planned course"}${closes}`;
  if (pick.reason === "free_elective") return `Free elective${closes}`;
  return `${pick.rule ?? "Requirement"}${closes || ` · ${cr}`}`;
}

function roleSummary(input: RoleInput): Pick<RoleData, "courses" | "terms" | "skills"> {
  const n = input.shown.length;
  const courses = `${n} course${n === 1 ? "" : "s"}`;
  if (input.status === "ready" && input.plan) {
    const { terms } = input.plan.sequence;
    const { planned, remaining } = input.plan.credits;
    const gaps = input.plan.skill_gaps;
    return {
      courses: `${courses} · ${planned} of ${remaining} cr remaining`,
      terms: `${terms.length} term${terms.length === 1 ? "" : "s"}`,
      skills: gaps.available
        ? `Plan covers ${gaps.skills_covered} of ${gaps.skills_considered} key skills`
        : "Skill coverage unavailable",
    };
  }
  const note = { loading: "…", error: "Plan unavailable", "needs-audit": "Upload your audit to plan", ready: "…" }[input.status];
  return { courses, terms: note, skills: input.status === "loading" ? "…" : "" };
}

/**
 * For each recommended course across every role, the taken courses it requires:
 * the parsed requirements when that role's sequence is in, else the catalog links.
 */
function prerequisiteLinks(roles: RoleInput[]): Map<string, Set<string>> {
  const leads = new Map<string, Set<string>>(); // taken code -> recommended codes it leads to
  const link = (taken: string, target: string) => {
    if (!leads.has(taken)) leads.set(taken, new Set());
    leads.get(taken)!.add(target);
  };
  for (const input of roles) {
    const shown = new Set(input.shown.map((r) => r.code));
    if (input.status === "ready" && input.plan) {
      for (const course of input.plan.sequence.terms.flatMap((t) => t.courses)) {
        if (shown.has(course.code)) for (const code of course.satisfied_by ?? []) link(code, course.code);
      }
    } else {
      for (const rec of input.shown) for (const { code } of rec.prerequisites ?? []) link(code, rec.code);
    }
  }
  return leads;
}

/**
 * The left column: taken courses ordered by how many recommended courses (across
 * all roles) they lead to, most first, at most MAX_LEFT. Courses that lead
 * nowhere are left out; if none leads anywhere, the first FALLBACK_LEFT are shown.
 */
export function leftColumn(roles: RoleInput[], audit: Audit | null) {
  const taken = takenCourses(audit);
  const leads = prerequisiteLinks(roles);
  const count = (code: string) => leads.get(code)?.size ?? 0;
  const linked = taken
    .map((course, order) => ({ ...course, leads: count(course.code), order }))
    .filter((c) => c.leads > 0)
    .sort((a, b) => b.leads - a.leads || a.order - b.order)
    .slice(0, MAX_LEFT);
  if (linked.length) return linked;
  return taken.slice(0, FALLBACK_LEFT).map((course, order) => ({ ...course, leads: 0, order }));
}

function takenCourses(audit: Audit | null): { code: string; title?: string; status: string }[] {
  const out: { code: string; title?: string; status: string }[] = [];
  const seen = new Set<string>();
  const add = (list: { code: string; title?: string }[] | undefined, status: string) => {
    for (const course of list ?? []) {
      if (!course.code || seen.has(course.code)) continue;
      seen.add(course.code);
      out.push({ code: course.code, title: course.title, status });
    }
  };
  add(audit?.courses_completed, "Completed");
  add(audit?.courses_in_progress, "In progress");
  add(audit?.courses_preregistered, "Registered");
  return out;
}

export function buildSkillGraph(roles: RoleInput[], audit: Audit | null, expanded: readonly string[]): SkillGraph {
  if (!roles.some((r) => r.role.rows.length)) return sampleGraph();

  // Left column: the taken courses that lead to the most recommended courses.
  const taken = leftColumn(roles, audit);
  const left = new Set(taken.map((c) => c.code));
  const nodes: GraphNode[] = taken.map((course, i) => ({
    id: currentId(course.code),
    type: "course",
    position: { x: 0, y: i * ROW_STEP },
    width: CARD_W,
    height: CARD_H,
    data: {
      kind: "current",
      code: course.code,
      label: course.code,
      subtitle: course.title,
      detail: course.leads
        ? `${course.status} · prerequisite for ${course.leads}`
        : course.status,
    },
  }));
  const edges: GraphEdge[] = [];

  let y = 0;
  for (const input of roles) {
    const soc = input.role.soc_code;
    if (!expanded.includes(soc)) {
      nodes.push({
        id: roleId(soc),
        type: "role",
        position: { x: ROLE_X, y },
        width: CARD_W + 40,
        height: ROLE_H,
        data: { soc, label: input.role.title, ...roleSummary(input) },
      });
      y += ROLE_H + ROLE_GAP;
      continue;
    }

    const columns = timelineColumns(input);
    const rows = Math.max(1, ...columns.map((c) => c.codes.length));
    const width = BOX_PAD * 2 + Math.max(1, columns.length) * COL_STEP - (COL_STEP - CARD_W);
    const height = BOX_HEADER + TIMELINE_H + rows * ROW_STEP + BOX_PAD - (ROW_STEP - CARD_H);
    const box = boxId(soc);
    nodes.push({
      id: box,
      type: "roleBox",
      position: { x: ROLE_X, y },
      width: Math.max(width, BOX_MIN_W), // room for the header controls
      height,
      data: {
        soc,
        label: input.role.title,
        terms: Math.max(1, input.terms ?? DEFAULT_TERMS),
        termTotal: input.plan?.sequence.terms.length ?? 0,
        timeline: {
          y: BOX_HEADER + 9,
          x1: BOX_PAD + 5,
          x2: BOX_PAD + (columns.length - 1) * COL_STEP + 5,
        },
      },
    });

    const rowByCode = new Map(input.shown.map((r) => [r.code, r]));
    const picks = new Map((input.status === "ready" ? (input.plan?.picks ?? []) : []).map((p) => [p.code, p]));
    columns.forEach((column, col) => {
      const x = BOX_PAD + col * COL_STEP;
      nodes.push({
        id: `term:${soc}:${col}`,
        type: "term",
        parentId: box,
        position: { x, y: BOX_HEADER },
        width: CARD_W,
        height: TIMELINE_H,
        data: { label: column.label, pending: column.pending },
      });
      column.codes.forEach((code, row) => {
        const rec = rowByCode.get(code);
        nodes.push({
          id: neededId(soc, code),
          type: "course",
          parentId: box,
          position: { x, y: BOX_HEADER + TIMELINE_H + row * ROW_STEP },
          width: CARD_W,
          height: CARD_H,
          data: {
            kind: "needed",
            code,
            label: code,
            subtitle: rec?.title,
            detail: pickReason(picks.get(code), rec?.credits),
          },
        });
      });
    });

    // Prerequisite lines for open roles only.
    const inBox = new Set(columns.flatMap((c) => c.codes));
    const add = (source: string, target: string, kind: GraphEdge["kind"]) => {
      const id = `${kind}:${source}->${target}`;
      if (!edges.some((e) => e.id === id)) edges.push({ id, source, target, kind });
    };
    const planned = input.status === "ready" && input.plan
      ? input.plan.sequence.terms.flatMap((t) => t.courses).filter((c) => inBox.has(c.code))
      : null;
    if (planned) {
      // Parsed requirements: every taken course that meets a clause, and the planned course waited on.
      for (const course of planned) {
        for (const code of course.satisfied_by ?? []) {
          if (left.has(code)) add(currentId(code), neededId(soc, course.code), "prerequisite");
        }
        for (const code of course.after) {
          if (inBox.has(code)) add(neededId(soc, code), neededId(soc, course.code), "inner");
        }
      }
    } else {
      // No sequence yet: the catalog's flat prerequisite links ("or" options included).
      for (const rec of input.shown) {
        for (const { code } of rec.prerequisites ?? []) {
          if (left.has(code)) add(currentId(code), neededId(soc, rec.code), "prerequisite-fallback");
          else if (inBox.has(code)) add(neededId(soc, code), neededId(soc, rec.code), "inner-fallback");
        }
      }
    }
    y += height + ROLE_GAP;
  }

  // Centre the two columns on each other: the shorter one (usually the current
  // courses) moves down by half the difference, whether roles are open or closed.
  const rolesHeight = Math.max(0, y - ROLE_GAP);
  const leftHeight = taken.length ? (taken.length - 1) * ROW_STEP + CARD_H : 0;
  const shift = (rolesHeight - leftHeight) / 2;
  for (const n of nodes) {
    if (n.parentId) continue; // box children are placed relative to their box
    const isLeft = n.id.startsWith("current:");
    if (shift > 0 && isLeft) n.position = { ...n.position, y: n.position.y + shift };
    if (shift < 0 && !isLeft) n.position = { ...n.position, y: n.position.y - shift };
  }

  // Parents before children, as React Flow requires.
  nodes.sort((a, b) => Number(Boolean(a.parentId)) - Number(Boolean(b.parentId)));
  return { nodes, edges, sample: false };
}

/** Shown when there are no recommendations: labelled sample courses and one sample role. */
function sampleGraph(): SkillGraph {
  const nodes: GraphNode[] = SAMPLE_CURRENT.map((code, i) => ({
    id: currentId(code),
    type: "course" as const,
    position: { x: 0, y: i * ROW_STEP },
    width: CARD_W,
    height: CARD_H,
    data: { kind: "current" as const, code, label: code, detail: "Sample" },
  }));
  nodes.push({
    id: roleId("sample"),
    type: "role",
    position: { x: ROLE_X, y: 0 },
    width: CARD_W + 40,
    height: ROLE_H,
    data: {
      soc: "sample",
      label: "Your careers",
      courses: `${SAMPLE_NEEDED.length} sample courses`,
      terms: "Search to plan terms",
      skills: "",
      sample: true,
    },
  });
  return { nodes, edges: [], sample: true };
}
