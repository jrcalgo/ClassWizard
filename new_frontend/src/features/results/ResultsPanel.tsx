import type { UseQueryResult } from "@tanstack/react-query";
import { PanelRightClose } from "lucide-react";
import { useEffect, type ReactNode } from "react";

import { ApiError } from "@/api/client";
import { useConceptMapCourses } from "@/api/queries";
import type {
  Audit,
  AuditCourse,
  PlanDetails,
  PlanPick,
  Recommendation,
  Sequence as SequenceData,
  SkillEntry,
  SkillGaps as SkillGapsData,
  SkillSwap,
} from "@/api/types";
import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@/components/ui/accordion";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useRolePlans, type RolePlan } from "@/features/plan/useRolePlans";
import { auditSummary, scoreCaption } from "@/lib/plan";
import { mapKey } from "@/lib/utils";
import { usePlanStore, type ResultsTab } from "@/state/planStore";

function Note({ children }: { children: ReactNode }) {
  return <p className="text-xs leading-5 text-muted">{children}</p>;
}

const listCodes = (codes: string[]) => codes.join(", ");
const anyOf = (codes: string[]) => (codes.length > 1 ? `one of ${codes.join(", ")}` : codes[0]);

const COMBINED = "combined";

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;
const courses = (n: number) => plural(n, "course");
const credits = (n: number) => `${Number.isInteger(n) ? n : n.toFixed(1)} cr`;

interface Group {
  id: string;
  title: string;
  /** e.g. "5 courses" or "4 missing". */
  meta: string;
  body: ReactNode;
}

/**
 * One collapsible group per role (independent of the graph's open roles). With a
 * single role its group starts open. Pass value/onValueChange to control it.
 */
function RoleGroups({
  groups,
  label,
  value,
  onValueChange,
  idPrefix,
}: {
  groups: Group[];
  label: string;
  value?: string[];
  onValueChange?: (value: string[]) => void;
  idPrefix?: string;
}) {
  const roleIds = groups.filter((g) => g.id !== COMBINED).map((g) => g.id);
  const control = value ? { value, onValueChange } : { defaultValue: roleIds.length === 1 ? roleIds : [] };
  return (
    <Accordion type="multiple" {...control} className="space-y-2" aria-label={label}>
      {groups.map((group) => (
        <AccordionItem key={group.id} value={group.id} id={idPrefix ? `${idPrefix}-${group.id}` : undefined}>
          <AccordionTrigger className="px-3 py-2.5 text-sm font-semibold">
            <span>
              {group.title} <span className="font-normal text-muted">· {group.meta}</span>
            </span>
          </AccordionTrigger>
          <AccordionContent className="space-y-3">{group.body}</AccordionContent>
        </AccordionItem>
      ))}
    </Accordion>
  );
}

function CourseCode({ code }: { code: string }) {
  const openConceptMap = usePlanStore((s) => s.openConceptMap);
  const { data: mapCourses = [] } = useConceptMapCourses();
  if (!mapCourses.includes(mapKey(code))) return <strong>{code}</strong>;
  return (
    <Button variant="tertiary" title="Show this course's concept map" onClick={() => openConceptMap(mapKey(code))}>
      {code}
    </Button>
  );
}

function pickLine(pick: PlanPick | undefined): string {
  if (!pick) return "";
  const closes = pick.closes.length ? `Closes ${pick.closes.join(", ")}` : "Closes no new skill gap";
  if (pick.reason === "prerequisite") return `Needed before ${pick.for ?? "a planned course"} · ${closes}`;
  if (pick.reason === "free_elective") return closes;
  return `${pick.rule ?? "Requirement"} · ${closes}`;
}

function CourseRow({ row, pick }: { row: Recommendation; pick?: PlanPick }) {
  // `met` is unknown on a reopened search until the PDF is uploaded again.
  const unmet = (row.prerequisites ?? []).filter((p) => p.met === false).map((p) => p.code);
  return (
    <li className="rounded-btn border bg-card p-3 text-sm">
      <div className="flex flex-wrap items-baseline gap-x-2">
        <CourseCode code={row.code} />
        <span>
          {row.title} · {row.credits} cr
        </span>
      </div>
      {pick && <p className="mt-1 text-muted">{pickLine(pick)}</p>}
      {!pick && unmet.length > 0 && (
        <p className="mt-1 text-xs text-muted">Prerequisites not found in your audit: {unmet.join(", ")}.</p>
      )}
    </li>
  );
}

const REASONS: { key: PlanPick["reason"]; title: string }[] = [
  { key: "required", title: "Required" },
  { key: "rule", title: "Requirement choices" },
  { key: "prerequisite", title: "Prerequisites" },
  { key: "free_elective", title: "Free electives" },
];

/** A career's plan grouped by why each course is in it, with the credits it uses. */
function RecommendedPlan({ rolePlan, ready }: { rolePlan: RolePlan; ready: boolean }) {
  const { shown, query } = rolePlan;
  if (!shown.length) return <Note>No course fits this career within your remaining requirements.</Note>;
  const rows = new Map(shown.map((r) => [r.code, r]));
  if (!ready || !query.data) {
    return (
      <div className="space-y-2">
        <Note>
          {ready ? "Working out why each course is in the plan…" : "Upload your DegreeWorks PDF again to see why each course is in the plan."}
        </Note>
        <ol className="space-y-2">
          {shown.map((row) => (
            <CourseRow key={row.code} row={row} />
          ))}
        </ol>
      </div>
    );
  }
  const data = query.data;
  const toCheck = [...data.unfilled, ...data.unreadable];
  const picked = new Set(data.picks.map((p) => p.code));
  const leftOut = shown.filter((row) => !picked.has(row.code));
  return (
    <div className="space-y-3">
      <p className="rounded-btn border bg-card p-2.5 text-xs">
        <strong>{credits(data.credits.remaining)}</strong> remaining · <strong>{credits(data.credits.planned)}</strong>{" "}
        planned · <strong>{credits(data.credits.open)}</strong> open
      </p>
      {REASONS.map(({ key, title }) => {
        const picks = data.picks.filter((p) => p.reason === key && rows.has(p.code));
        if (!picks.length) return null;
        return (
          <section key={key} aria-label={title}>
            <h4 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted">
              {title} ({picks.length})
            </h4>
            <ol className="space-y-2">
              {picks.map((pick) => (
                <CourseRow key={pick.code} row={rows.get(pick.code)!} pick={pick} />
              ))}
            </ol>
          </section>
        );
      })}
      {leftOut.length > 0 && (
        <section aria-label="Left out of the plan">
          <h4 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted">
            Left out of the plan ({leftOut.length})
          </h4>
          <Note>Taken since this search was saved, or no longer in the catalog.</Note>
          <ol className="mt-1.5 space-y-2">
            {leftOut.map((row) => (
              <CourseRow key={row.code} row={row} />
            ))}
          </ol>
        </section>
      )}
      {toCheck.length > 0 && (
        <section className="rounded-btn border bg-card p-3 text-sm" aria-label="Requirements to check">
          <p className="mb-1 font-semibold">Requirements to check</p>
          <ul className="space-y-1 text-muted">
            {toCheck.map((r, i) => (
              <li key={i}>
                <strong className="text-text">{r.block || "Requirement"}</strong>: {r.text || "not readable from the audit"}
                {r.reason ? ` (${r.reason})` : " (could not be read; check it with your advisor)"}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

function Recommended({ plans, ready }: { plans: RolePlan[]; ready: boolean }) {
  const plan = usePlanStore((s) => s.plan);
  if (!plan) return null;
  if (plan.recommendError) {
    return <p className="rounded-btn border bg-card-alt p-3 text-sm">{plan.recommendError}</p>;
  }
  const result = plan.recommendation;
  if (!result || !result.recommendations.length) {
    return <p className="text-sm text-muted">No course fits your remaining requirements and credits.</p>;
  }
  return (
    <div className="space-y-3">
      <Note>
        For each career: your remaining degree requirements filled with the courses that close the most of its skill gaps,
        then free electives, within the credits you still need. {scoreCaption(result)} only breaks ties.
      </Note>
      <RoleGroups
        label="Recommended courses by career"
        groups={plans.map((rolePlan) => ({
          id: rolePlan.role.soc_code,
          title: rolePlan.role.title,
          meta: courses(rolePlan.shown.length),
          body: <RecommendedPlan rolePlan={rolePlan} ready={ready} />,
        }))}
      />
    </div>
  );
}

/** Loading, error and needs-audit states around one group's /plan result. */
function PlanState({
  query,
  what,
  ready,
  children,
}: {
  query: UseQueryResult<PlanDetails>;
  what: string;
  ready: boolean;
  children: (data: PlanDetails) => ReactNode;
}) {
  const plan = usePlanStore((s) => s.plan);
  if (!plan) return null;
  if (plan.needsAudit) return <Note>Upload your DegreeWorks PDF again to build the {what}.</Note>;
  if (!ready) return <Note>There are no recommended courses to build the {what} from.</Note>;
  if (query.isPending) {
    return (
      <p className="flex items-center gap-2 text-sm text-muted">
        <Spinner /> Building the {what}…
      </p>
    );
  }
  if (query.isError) {
    const detail = query.error instanceof ApiError ? query.error.detail : "";
    return (
      <p className="rounded-btn border bg-card p-3 text-sm">
        The {what} could not be built.{detail ? ` ${detail}` : ""}
      </p>
    );
  }
  return <>{children(query.data)}</>;
}

function SequenceView({ sequence }: { sequence: SequenceData }) {
  const priority = usePlanStore((s) => s.plan?.prefs.priority);
  return (
    <div className="space-y-3">
      <Note>
        At most {sequence.credit_limit} credits a term
        {sequence.summer_limit != null ? ` (${sequence.summer_limit} in summer)` : ", without summer terms"}. A course
        comes after the planned courses it requires.{" "}
        {priority === "Close skill gaps"
          ? "Courses that close a skill gap go first."
          : "Courses that other planned courses wait on go first."}
      </Note>
      <div className="grid gap-2.5 sm:grid-cols-2">
        {sequence.terms.map((term) => (
          <article key={term.term} className="rounded-btn border bg-card p-3" aria-label={term.term}>
            <h4 className="mb-1.5 flex items-baseline justify-between gap-2 text-sm font-bold">
              {term.term}
              <span className="text-xs font-semibold text-muted">{term.credits} cr</span>
            </h4>
            {term.courses.map((course) => (
              <p key={course.code} className="mb-1.5 text-sm">
                <strong className="block">{course.code}</strong>
                <span className="text-muted">
                  {course.title}
                  {course.credit_label ? ` · ${course.credit_label} cr` : ""}
                </span>
                {course.after.length > 0 && <span className="block text-xs text-muted">After {listCodes(course.after)}</span>}
              </p>
            ))}
          </article>
        ))}
      </div>
      {sequence.checks.length > 0 && (
        <div className="rounded-btn border bg-card p-3 text-sm">
          <p className="mb-1 font-semibold">Check these prerequisites</p>
          <ul className="space-y-1 text-muted">
            {sequence.checks.map((check) => (
              <li key={check.code}>
                <strong className="text-text">{check.code}</strong> needs {check.needs.map(anyOf).join(" and ")}, which is
                not in your audit or this plan.
              </li>
            ))}
          </ul>
        </div>
      )}
      {sequence.unscheduled.length > 0 && <Note>Could not be placed: {listCodes(sequence.unscheduled)}.</Note>}
      {sequence.skipped.length > 0 && (
        <Note>Left out because this audit no longer needs them: {listCodes(sequence.skipped)}.</Note>
      )}
      {sequence.not_in_catalog.length > 0 && (
        <Note>Not in the catalog, so not planned: {listCodes(sequence.not_in_catalog)}.</Note>
      )}
    </div>
  );
}

function Sequence() {
  const { roles, combined, ready } = useRolePlans();
  const groups: Group[] = roles.map(({ role, shown, query }) => ({
    id: role.soc_code,
    title: role.title,
    meta: courses(shown.length),
    body: (
      <PlanState query={query} what="sequence" ready={ready && shown.length > 0}>
        {(data) => <SequenceView sequence={data.sequence} />}
      </PlanState>
    ),
  }));
  if (combined) {
    groups.push({
      id: COMBINED,
      title: "All roles combined",
      meta: courses(combined.courseCodes.length),
      body: (
        <PlanState query={combined.query} what="combined sequence" ready={ready && combined.courseCodes.length > 0}>
          {(data) => <SequenceView sequence={data.sequence} />}
        </PlanState>
      ),
    });
  }
  return (
    <div className="space-y-3">
      <Note>Each career's recommended courses spread over the coming terms, as if you pursued that career alone.</Note>
      <RoleGroups label="Sequence by career" groups={groups} />
      <Note>
        Only the recommended courses are planned. Other requirements in your audit, and which terms a course is offered,
        are not included; confirm with your advisor.
      </Note>
    </div>
  );
}

function Swap({ swap }: { swap: SkillSwap | null }) {
  if (!swap) {
    return <p className="mt-1.5 text-xs text-muted">No course that fits your degree and remaining credits covers it.</p>;
  }
  return (
    <p className="mt-1.5 text-sm">
      <span className="mr-1.5 rounded-full bg-green/10 px-2 py-0.5 text-[11px] font-semibold text-green">
        {swap.replaces ? "Swap" : "Add"}
      </span>
      Take <strong>{swap.code}</strong>
      {swap.title ? <span className="text-muted"> {swap.title}</span> : null}
      {swap.replaces ? (
        <>
          {" "}
          instead of <strong>{swap.replaces}</strong> ({swap.rule})
        </>
      ) : (
        " with your open credits"
      )}
      <span className="block text-xs text-muted">Its syllabus covers “{swap.concept}”.</span>
    </p>
  );
}

function SkillRow({ entry, children }: { entry: SkillEntry; children?: ReactNode }) {
  return (
    <li className="rounded-btn border bg-card p-3 text-sm">
      <div className="flex flex-wrap items-baseline justify-between gap-x-2">
        <strong>{entry.skill}</strong>
        <span className="text-xs text-muted">
          {entry.current} → {entry.target}
        </span>
      </div>
      <p className="mt-0.5 text-xs text-muted">
        {entry.kind === "knowledge" ? "Knowledge area" : "Skill"} · importance {entry.importance.toFixed(1)} of 5 · needs{" "}
        {plural(entry.courses_needed, "course")}
      </p>
      {children}
    </li>
  );
}

function SkillSection({ title, count, children }: { title: string; count: number; children: ReactNode }) {
  return (
    <section aria-label={title}>
      <h4 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted">
        {title} ({count})
      </h4>
      {count ? <ol className="space-y-2">{children}</ol> : <Note>None.</Note>}
    </section>
  );
}

function SkillGapsView({ data }: { data: SkillGapsData }) {
  if (!data.available) return <Note>Skill evidence is being rebuilt. Try again in a few minutes.</Note>;
  const counted = data.courses_counted.length;
  const missing = data.courses_without_syllabus;
  return (
    <div className="space-y-4">
      <Note>
        With this plan, {data.skills_covered} of the {data.skills_considered} important skills and knowledge areas for this
        career (O*NET importance 3+ of 5) are covered. Your own coverage comes from the syllabi of {counted} completed or
        in-progress course{counted === 1 ? "" : "s"}
        {missing.length > 0
          ? `; ${listCodes(missing)} ${missing.length === 1 ? "has" : "have"} no syllabus on file, so ${missing.length === 1 ? "it is" : "they are"} not counted`
          : ""}
        .
      </Note>
      <SkillSection title="Still missing" count={data.missing.length}>
        {data.missing.map((entry) => (
          <SkillRow key={entry.skill} entry={entry}>
            {(entry.covered_by.length > 0 || entry.planned_by.length > 0) && (
              <p className="mt-0.5 text-xs text-muted">
                Partly covered by {listCodes([...entry.covered_by, ...entry.planned_by])}
              </p>
            )}
            <Swap swap={entry.swap} />
          </SkillRow>
        ))}
      </SkillSection>
      <SkillSection title="Covered by recommended courses" count={data.covered_by_plan.length}>
        {data.covered_by_plan.map((entry) => (
          <SkillRow key={entry.skill} entry={entry}>
            <p className="mt-1 text-xs">
              By <strong>{listCodes(entry.planned_by)}</strong>
              {entry.covered_by.length > 0 ? <span className="text-muted"> with your {listCodes(entry.covered_by)}</span> : null}
            </p>
          </SkillRow>
        ))}
      </SkillSection>
      <SkillSection title="Already covered by your courses" count={data.already_covered.length}>
        {data.already_covered.map((entry) => (
          <SkillRow key={entry.skill} entry={entry}>
            <p className="mt-1 text-xs">
              By <strong>{listCodes(entry.covered_by)}</strong>
            </p>
          </SkillRow>
        ))}
      </SkillSection>
    </div>
  );
}

function SkillGaps() {
  const { roles, ready } = useRolePlans();
  const open = usePlanStore((s) => s.openGapGroups);
  const setOpen = usePlanStore((s) => s.setOpenGapGroups);
  const scrollTo = usePlanStore((s) => s.scrollToGap);
  const clearScroll = usePlanStore((s) => s.clearScrollToGap);
  useEffect(() => {
    if (!scrollTo) return;
    // After the tab and group have rendered.
    const id = window.requestAnimationFrame(() => {
      document.getElementById(`gaps-${scrollTo}`)?.scrollIntoView({ behavior: "smooth", block: "start" });
      clearScroll();
    });
    return () => window.cancelAnimationFrame(id);
  }, [scrollTo, clearScroll]);
  return (
    <div className="space-y-3">
      <RoleGroups
        label="Skill gaps by career"
        value={open}
        onValueChange={setOpen}
        idPrefix="gaps"
        groups={roles.map(({ role, shown, query }) => ({
          id: role.soc_code,
          title: role.title,
          meta: query.data ? `${query.data.skill_gaps.missing.length} missing` : "…",
          body: (
            <PlanState query={query} what="skill gaps" ready={ready && shown.length > 0}>
              {(data) => <SkillGapsView data={data.skill_gaps} />}
            </PlanState>
          ),
        }))}
      />
      <Note>
        Levels: Basic needs one covering course, Intermediate two, Advanced three (from the O*NET level for the career). A
        course covers a skill when its syllabus names a closely matching concept. Swaps stay within your degree's
        requirements and remaining credits.
      </Note>
    </div>
  );
}

function CourseList({ title, courses }: { title: string; courses: AuditCourse[] }) {
  if (!courses.length) return null;
  return (
    <section>
      <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted">
        {title} ({courses.length})
      </h4>
      <ul className="divide-y rounded-btn border bg-card-alt text-sm">
        {courses.map((c, i) => (
          <li key={`${c.code}-${i}`} className="flex gap-2 px-3 py-1.5">
            <strong className="shrink-0">{c.code}</strong>
            <span className="truncate text-muted">{c.title}</span>
            {c.grade && <span className="ml-auto shrink-0 text-xs text-muted">{c.grade}</span>}
          </li>
        ))}
      </ul>
    </section>
  );
}

function AuditTab({ audit }: { audit: Audit | null }) {
  if (!audit) return <p className="text-sm text-muted">No audit loaded.</p>;
  return (
    <div className="space-y-3">
      <p className="rounded-btn border bg-card-alt p-3 text-sm">{auditSummary(audit)}</p>
      <CourseList title="In progress" courses={audit.courses_in_progress ?? []} />
      <CourseList title="Preregistered" courses={audit.courses_preregistered ?? []} />
      <CourseList title="Completed" courses={audit.courses_completed ?? []} />
      {(audit.courses_not_taken ?? []).length > 0 && (
        <section>
          <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted">
            Still needed ({audit.courses_not_taken.length})
          </h4>
          <ul className="divide-y rounded-btn border bg-card-alt text-sm">
            {audit.courses_not_taken.map((r, i) => (
              <li key={i} className="px-3 py-1.5">
                <span className="font-semibold">{r.block}</span>
                {r.course_codes?.length ? <span className="text-muted"> · {r.course_codes.join(", ")}</span> : null}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

function RecommendedTab() {
  const { roles, ready } = useRolePlans();
  return <Recommended plans={roles} ready={ready} />;
}

export function ResultsPanel() {
  const audit = usePlanStore((s) => s.audit);
  const setResultsOpen = usePlanStore((s) => s.setResultsOpen);
  const tab = usePlanStore((s) => s.resultsTab);
  const setTab = usePlanStore((s) => s.setResultsTab);
  return (
    <aside
      aria-label="Plan results"
      className="flex h-full w-full flex-col border-l bg-card lg:w-[400px]"
    >
      <Tabs value={tab} onValueChange={(v) => setTab(v as ResultsTab)} className="flex min-h-0 flex-1 flex-col">
        <div className="flex items-center gap-2 border-b px-3 py-2">
          <TabsList className="flex-1 justify-start overflow-x-auto">
            <TabsTrigger value="recommended">Recommended</TabsTrigger>
            <TabsTrigger value="sequence">Sequence</TabsTrigger>
            <TabsTrigger value="gaps">Skill gaps</TabsTrigger>
            <TabsTrigger value="audit">Audit</TabsTrigger>
          </TabsList>
          <Button variant="ghost" size="icon" aria-label="Hide results" title="Hide results" onClick={() => setResultsOpen(false)}>
            <PanelRightClose />
          </Button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto p-4">
          <TabsContent value="recommended">
            <RecommendedTab />
          </TabsContent>
          <TabsContent value="sequence">
            <Sequence />
          </TabsContent>
          <TabsContent value="gaps">
            <SkillGaps />
          </TabsContent>
          <TabsContent value="audit">
            <AuditTab audit={audit} />
          </TabsContent>
        </div>
      </Tabs>
    </aside>
  );
}
