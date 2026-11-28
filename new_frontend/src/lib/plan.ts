// Pure helpers ported from the Streamlit app (frontend/src/app.py) so behaviour matches.
import { ApiError } from "@/api/client";
import type { Audit, ChatMessage, Evidence, ExplainResponse, PlanPrefs, RecommendResponse } from "@/api/types";

export const MAX_CAREERS = 5; // backend/main.py _MAX_CAREERS
export const FALLBACK_SOURCES = 3; // sources shown when the model's answer is unavailable

export const AUDIT_GONE = "The audit is gone. Upload the DegreeWorks PDF again.";

export function auditSummary(audit: Audit): string {
  return (
    `${audit.major} (${audit.catalog_year}): ` +
    `${audit.credits_applied} of ${audit.credits_required} credits applied. ` +
    `${audit.courses_completed?.length ?? 0} completed, ` +
    `${audit.courses_in_progress?.length ?? 0} in progress, ` +
    `${audit.courses_preregistered?.length ?? 0} preregistered, ` +
    `${audit.courses_not_taken?.length ?? 0} still needed.`
  );
}

export function careerLabel(prefs: Pick<PlanPrefs, "careers">): string {
  const titles = prefs.careers.map((c) => c.title);
  if (titles.length === 0) return "your selected careers";
  if (titles.length === 1) return titles[0];
  if (titles.length === 2) return `${titles[0]} and ${titles[1]}`;
  return `${titles.slice(0, -1).join(", ")}, and ${titles[titles.length - 1]}`;
}

export type MatchLabel = "Strong match" | "Moderate match" | "Weaker match" | "Match";

/** Relative label: scores rank courses, they do not measure skill. */
export function matchLabel(score: number, top: number): MatchLabel {
  if (top <= 0) return "Match";
  const ratio = score / top;
  if (ratio >= 0.85) return "Strong match";
  if (ratio >= 0.6) return "Moderate match";
  return "Weaker match";
}

export function scoreCaption(result: Pick<RecommendResponse, "scoring_method">): string {
  return result.scoring_method === "spark_hybrid" || result.scoring_method === "spark_blended"
    ? "Career rating (0–5)"
    : "Description similarity";
}

export function occupationScores(row: RecommendResponse["recommendations"][number]): Record<string, number> {
  return row.score_by_occupation ?? row.similarity_by_occupation ?? {};
}

export function bestOccupation(row: RecommendResponse["recommendations"][number]): string | null {
  const scores = occupationScores(row);
  let best: string | null = null;
  for (const [soc, value] of Object.entries(scores)) {
    if (best === null || value > scores[best]) best = soc;
  }
  return best;
}

export function recommendError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 422 && error.detail.includes("catalog"))
      return `Recommendations are unavailable for this audit: ${error.detail}.`;
    if (error.status === 404) return "The audit expired. Upload it again.";
    if (error.status === 409) return "Recommendations are unavailable: course data is still loading.";
    return `Recommendations are unavailable. ${error.detail}`;
  }
  return "Recommendations are unavailable.";
}

/** First chat message in explain mode: built from /recommend, no model call. */
export function recommendationSeed(prefs: PlanPrefs, audit: Audit, result: RecommendResponse | null): string {
  const rows = (result?.recommendations ?? []).slice(0, 3);
  if (!rows.length) return `Parsed ${prefs.filename}. ${auditSummary(audit)}`;
  const picks = rows.map((r) => `${r.code} ${r.title}`).join(", ");
  return (
    `Parsed ${prefs.filename}. ${auditSummary(audit)} ` +
    `For ${careerLabel(prefs)}, the closest matches among your remaining ` +
    `courses are ${picks}. Ask why a course fits, or about any course code.`
  );
}

/** Draft sent to /chat in chat mode for the first message. */
export function chatSeedPrompt(prefs: PlanPrefs, audit: Audit): string {
  const summer = prefs.include_summer
    ? "Summer 2027 stays in the sequence as a lighter term."
    : "Summer 2027 is listed as an optional lighter term.";
  const priority =
    prefs.priority === "Finish sooner"
      ? "finishing sooner, with the smaller terms first"
      : "closing skill gaps first: SQL, statistics, then communication";
  const seed =
    `Parsed ${prefs.filename}. ${auditSummary(audit)} ` +
    `For ${careerLabel(prefs)}, the sample plan favors ` +
    `${priority}. You set a cap of ${prefs.credits} credits per term; the ` +
    `cards below are a fixed sample, not a schedule rebuilt to that cap. ` +
    `${summer} Fall 2026 starts with ITSC 3160 and STAT 2122. Spring 2027 ` +
    "adds ITSC 3146 and COMM 2100. Summer 2027 is ITSC 3688. Fall 2027 " +
    "finishes with ITSC 4850 and STAT 3110.";
  return "Write the first recommendation from this parsed-audit draft. Do not copy the draft verbatim.\n\n" + seed;
}

/** Assistant message for an /explain answer, with its cited sources attached. */
export function explainMessage(payload: ExplainResponse): ChatMessage {
  const evidence = new Map(payload.evidence.map((item) => [item.id, item]));
  let sources: Evidence[] = payload.citations
    .map((id) => evidence.get(id))
    .filter((item): item is Evidence => Boolean(item));
  let content = payload.answer || "The reply could not be generated.";
  if (!payload.grounded) {
    content =
      "This answer could not be checked against its sources, so here are the " +
      "facts that best match your question instead.";
    sources = payload.evidence.slice(0, FALLBACK_SOURCES);
  }
  return { role: "assistant", content, sources };
}

export function explainErrorMessage(error: unknown): ChatMessage {
  if (error instanceof ApiError) {
    if (error.status === 404) return { role: "assistant", content: AUDIT_GONE };
    const evidence = error.body.evidence;
    if (error.status === 503 && Array.isArray(evidence) && evidence.length) {
      return {
        role: "assistant",
        content:
          "The language model is unavailable (start Ollama, or set EXPLAIN_MODEL in .env), " +
          "so here are the facts that best match your question.",
        sources: (evidence as Evidence[]).slice(0, FALLBACK_SOURCES),
      };
    }
    if (error.timedOut) return { role: "assistant", content: "The reply timed out." };
    return { role: "assistant", content: `The reply could not be generated. ${error.detail}` };
  }
  return { role: "assistant", content: "The reply could not be generated." };
}

export function chatReplyMessage(reply: string | undefined): ChatMessage {
  return { role: "assistant", content: reply || "The reply could not be generated." };
}

export function chatErrorMessage(error: unknown): ChatMessage {
  if (error instanceof ApiError) {
    if (error.status === 404) return { role: "assistant", content: AUDIT_GONE };
    if (error.timedOut) return { role: "assistant", content: "The reply timed out." };
    return { role: "assistant", content: `The reply could not be generated. ${error.detail}` };
  }
  return { role: "assistant", content: "The reply could not be generated." };
}

export function uploadErrorMessage(error: unknown): string {
  if (error instanceof ApiError && error.status === 422) return "That PDF could not be read as a DegreeWorks audit.";
  return "The audit could not be saved.";
}

// ---- sample data (labelled as samples in the UI, exactly as before)

export const TERMS: { term: string; courses: [string, string, number][] }[] = [
  {
    term: "Fall 2026",
    courses: [
      ["ITSC 3160", "Database Design and Implementation", 3],
      ["STAT 2122", "Introduction to Statistics II", 3],
    ],
  },
  {
    term: "Spring 2027",
    courses: [
      ["ITSC 3146", "Intro to Operating Systems and Networking", 3],
      ["COMM 2100", "Introduction to Communication Theory", 3],
    ],
  },
  { term: "Summer 2027", courses: [["ITSC 3688", "Computers and Their Impact on Society", 3]] },
  {
    term: "Fall 2027",
    courses: [
      ["ITSC 4850", "Senior Project", 3],
      ["STAT 3110", "Applied Regression", 3],
    ],
  },
];

export const SKILL_GAPS = [
  { skill: "SQL", current: "Intro", target: "Proficient", course: "ITSC 3160" },
  { skill: "Statistics", current: "Introductory", target: "Intermediate", course: "STAT 2122" },
  { skill: "Communication", current: "Developing", target: "Proficient", course: "COMM 2100" },
];

export const SAMPLE_CURRENT = ["ITSC 1212", "STAT 1220", "WRDS 1103"];
export const SAMPLE_NEEDED = ["ITSC 3160", "STAT 2122", "COMM 2100"];

/** Concept map shown by default: recommended, then audit courses, then ITSC 3160, then the first. */
export function defaultConceptCourse(
  courses: string[],
  result: RecommendResponse | null,
  audit: Audit | null,
): string | null {
  if (!courses.length) return null;
  const available = new Set(courses);
  const key = (code: string) => code.trim().toUpperCase().replace(/ /g, "_");
  const preferred: string[] = (result?.recommendations ?? []).map((r) => r.code);
  if (audit) {
    for (const course of [...(audit.courses_in_progress ?? []), ...(audit.courses_completed ?? [])]) {
      if (typeof course.code === "string") preferred.push(course.code);
    }
    for (const requirement of audit.courses_not_taken ?? []) {
      preferred.push(...(requirement.course_codes ?? []));
    }
  }
  const hit = preferred.map(key).find((code) => available.has(code));
  if (hit) return hit;
  return available.has("ITSC_3160") ? "ITSC_3160" : courses[0];
}
