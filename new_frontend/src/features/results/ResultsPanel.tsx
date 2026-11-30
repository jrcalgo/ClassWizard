import { PanelRightClose } from "lucide-react";
import { useMemo, type ReactNode } from "react";

import { ApiError } from "@/api/client";
import { useConceptMapCourses, usePlanDetails } from "@/api/queries";
import type { Audit, AuditCourse, PlanDetails, SkillGap } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { auditSummary, bestOccupation, matchLabel, scoreCaption } from "@/lib/plan";
import { mapKey } from "@/lib/utils";
import { usePlanStore } from "@/state/planStore";

function Note({ children }: { children: ReactNode }) {
  return <p className="text-xs leading-5 text-muted">{children}</p>;
}

const listCodes = (codes: string[]) => codes.join(", ");
const anyOf = (codes: string[]) => (codes.length > 1 ? `one of ${codes.join(", ")}` : codes[0]);

function Recommended() {
  const plan = usePlanStore((s) => s.plan);
  const openConceptMap = usePlanStore((s) => s.openConceptMap);
  const { data: mapCourses = [] } = useConceptMapCourses();
  const available = new Set(mapCourses);
  if (!plan) return null;
  if (plan.recommendError) {
    return <p className="rounded-btn border bg-card-alt p-3 text-sm">{plan.recommendError}</p>;
  }
  const result = plan.recommendation;
  const rows = result?.recommendations ?? [];
  if (!result || !rows.length) {
    return <p className="text-sm text-muted">No still-needed courses with a named course code were found in this audit.</p>;
  }
  const titles = Object.fromEntries(result.occupations.map((o) => [o.soc_code, o.title]));
  const top = rows[0].score;
  const unmatched = result.unmatched.map((u) => u.code);
  return (
    <div className="space-y-3">
      <p className="text-xs font-semibold uppercase tracking-wide text-muted">{scoreCaption(result)}</p>
      <ol className="space-y-2.5">
        {rows.map((row) => {
          const best = bestOccupation(row);
          const hasMap = available.has(mapKey(row.code));
          // `met` is unknown on a reopened search until the PDF is uploaded again.
          const unmet = (row.prerequisites ?? []).filter((p) => p.met === false).map((p) => p.code);
          const blocks = row.requirement_blocks ?? [];
          return (
            <li key={row.code} className="rounded-btn border bg-card-alt p-3 text-sm">
              <div className="flex flex-wrap items-baseline gap-x-2">
                {hasMap ? (
                  <Button
                    variant="tertiary"
                    title="Show this course's concept map"
                    onClick={() => openConceptMap(mapKey(row.code))}
                  >
                    {row.code}
                  </Button>
                ) : (
                  <strong>{row.code}</strong>
                )}
                <span>
                  {row.title} · {row.credits} cr
                </span>
              </div>
              <p className="mt-1 text-muted">
                {matchLabel(row.score, top)} for {best ? (titles[best] ?? best) : "selected careers"}
                {blocks.length
                  ? ` · satisfies ${blocks.join(", ")}`
                  : plan.needsAudit
                    ? ""
                    : " · satisfies a listed requirement"}
              </p>
              {unmet.length > 0 && (
                <p className="mt-1 text-xs text-muted">
                  Prerequisites not found in your audit: {unmet.join(", ")}. An alternative course may already satisfy
                  them.
                </p>
              )}
            </li>
          );
        })}
      </ol>
      {unmatched.length > 0 && (
        <p className="text-xs text-muted">
          Not in the {result.catalog ?? "loaded"} catalog: {unmatched.join(", ")}
        </p>
      )}
    </div>
  );
}

/**
 * Sequence and skill gaps for the plan on screen, from POST /plan. They need the
 * audit in this page's session, so a reopened search waits for its PDF.
 */
function PlanDetailsTab({ what, children }: { what: string; children: (data: PlanDetails) => ReactNode }) {
  const plan = usePlanStore((s) => s.plan);
  const sessionId = usePlanStore((s) => s.sessionId);
  const recommendation = plan?.recommendation;
  const codes = useMemo(() => (recommendation?.recommendations ?? []).map((r) => r.code), [recommendation]);
  const ready = Boolean(plan && !plan.needsAudit && !plan.recommendError);
  const query = usePlanDetails(sessionId, plan?.prefs ?? null, codes, ready);

  if (!plan) return null;
  if (plan.needsAudit) return <Note>Upload your DegreeWorks PDF again to build the {what}.</Note>;
  if (plan.recommendError || !codes.length) return <Note>There are no recommended courses to build the {what} from.</Note>;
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
      <p className="rounded-btn border bg-card-alt p-3 text-sm">
        The {what} could not be built.{detail ? ` ${detail}` : ""}
      </p>
    );
  }
  return <>{children(query.data)}</>;
}

function Sequence() {
  const priority = usePlanStore((s) => s.plan?.prefs.priority);
  return (
    <PlanDetailsTab what="sequence">
      {({ sequence }) => (
        <div className="space-y-3">
          <Note>
            Your recommended courses spread over the coming terms, at most {sequence.credit_limit} credits a term
            {sequence.summer_limit != null ? ` (${sequence.summer_limit} in summer)` : ", without summer terms"}. A course
            comes after the planned courses it requires.{" "}
            {priority === "Close skill gaps"
              ? "Courses that close a skill gap go first."
              : "Courses that other planned courses wait on go first."}
          </Note>
          <div className="grid gap-2.5 sm:grid-cols-2">
            {sequence.terms.map((term) => (
              <article key={term.term} className="rounded-btn border bg-card-alt p-3" aria-label={term.term}>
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
                    {course.after.length > 0 && (
                      <span className="block text-xs text-muted">After {listCodes(course.after)}</span>
                    )}
                  </p>
                ))}
              </article>
            ))}
          </div>
          {sequence.checks.length > 0 && (
            <div className="rounded-btn border bg-card-alt p-3 text-sm">
              <p className="mb-1 font-semibold">Check these prerequisites</p>
              <ul className="space-y-1 text-muted">
                {sequence.checks.map((check) => (
                  <li key={check.code}>
                    <strong className="text-text">{check.code}</strong> needs {check.needs.map(anyOf).join(" and ")}, which
                    is not in your audit or this plan.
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
          <Note>
            Only the recommended courses are planned. Other requirements in your audit, and which terms a course is
            offered, are not included; confirm with your advisor.
          </Note>
        </div>
      )}
    </PlanDetailsTab>
  );
}

const SOURCE_LABEL: Record<NonNullable<SkillGap["course"]>["source"], string> = {
  recommended: "Recommended",
  still_needed: "Still needed",
  elective: "Elective idea",
};

function GapRow({ gap }: { gap: SkillGap }) {
  return (
    <li className="rounded-btn border bg-card-alt p-3 text-sm">
      <div className="flex flex-wrap items-baseline justify-between gap-x-2">
        <strong>{gap.skill}</strong>
        <span className="text-xs text-muted">
          {gap.current} → {gap.target}
        </span>
      </div>
      <p className="mt-0.5 text-xs text-muted">
        {gap.kind === "knowledge" ? "Knowledge area" : "Skill"} for {gap.careers.join(", ")} · importance{" "}
        {gap.importance.toFixed(1)} of 5
        {gap.covered_by.length > 0 ? ` · covered so far by ${listCodes(gap.covered_by)}` : ""}
      </p>
      <p className="mt-1.5">
        {gap.course ? (
          <>
            <span className="mr-1.5 rounded-full bg-green/10 px-2 py-0.5 text-[11px] font-semibold text-green">
              {SOURCE_LABEL[gap.course.source]}
            </span>
            <strong>{gap.course.code}</strong>
            {gap.course.title ? <span className="text-muted"> {gap.course.title}</span> : null}
            <span className="block text-xs text-muted">Its syllabus covers “{gap.course.concept}”.</span>
          </>
        ) : (
          <span className="text-muted">No catalog course matches this skill closely.</span>
        )}
      </p>
    </li>
  );
}

function SkillGaps() {
  return (
    <PlanDetailsTab what="skill gaps">
      {({ skill_gaps: data }) => {
        if (!data.available) {
          return <Note>Skill evidence is being rebuilt. Try again in a few minutes.</Note>;
        }
        const counted = data.courses_counted.length;
        const missing = data.courses_without_syllabus;
        return (
          <div className="space-y-3">
            <Note>
              Your courses cover {data.skills_covered} of the {data.skills_considered} important skills and knowledge
              areas for your careers (O*NET importance 3+ of 5). Coverage comes from the syllabi of {counted} completed
              or in-progress course{counted === 1 ? "" : "s"}
              {missing.length > 0 ? `; ${listCodes(missing)} ${missing.length === 1 ? "has" : "have"} no syllabus on file, so ${missing.length === 1 ? "it is" : "they are"} not counted` : ""}
              .
            </Note>
            {data.gaps.length ? (
              <ol className="space-y-2">
                {data.gaps.map((gap) => (
                  <GapRow key={gap.skill} gap={gap} />
                ))}
              </ol>
            ) : (
              <p className="rounded-btn border bg-card-alt p-3 text-sm">
                Your courses already cover every important skill for these careers.
              </p>
            )}
            <Note>
              Levels: Basic needs one covering course, Intermediate two, Advanced three (from the O*NET level for the
              career). A course covers a skill when its syllabus names a closely matching concept.
            </Note>
          </div>
        );
      }}
    </PlanDetailsTab>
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

export function ResultsPanel() {
  const audit = usePlanStore((s) => s.audit);
  const setResultsOpen = usePlanStore((s) => s.setResultsOpen);
  return (
    <aside
      aria-label="Plan results"
      className="flex h-full w-full flex-col border-l bg-card lg:w-[400px]"
    >
      <Tabs defaultValue="recommended" className="flex min-h-0 flex-1 flex-col">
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
            <Recommended />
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
