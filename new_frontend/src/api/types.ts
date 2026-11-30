// Shapes returned by the FastAPI backend (backend/main.py, ai/recommendations/ranking.py,
// data/degreeworks/parser.py, backend/accounts/routes.py).

export interface AuditCourse {
  code: string;
  title?: string;
  grade?: string;
  credits?: number | string;
  term?: string;
}

export interface AuditRequirement {
  block: string;
  text: string;
  course_codes: string[];
}

export interface Audit {
  degree?: string;
  audit_date?: string;
  level?: string;
  classification?: string;
  program?: string;
  major: string;
  college?: string;
  catalog_year: string;
  credits_required: number | string;
  credits_applied: number | string;
  courses_completed: AuditCourse[];
  courses_in_progress: AuditCourse[];
  courses_preregistered: AuditCourse[];
  courses_not_taken: AuditRequirement[];
}

export interface AuditResponse {
  session_id: string;
  audit: Audit;
}

export interface Occupation {
  soc_code: string;
  title: string;
}

/** A career group: a SOC job family, or a computing sub-group inside one. */
export interface OccupationGroup {
  name: string;
  occupations?: Occupation[];
  subgroups?: { name: string; occupations: Occupation[] }[];
}

export interface OccupationsResponse {
  groups: OccupationGroup[];
}

export type ScoringMethod = "cosine_similarity" | "spark_hybrid" | "spark_blended";

export interface Recommendation {
  code: string;
  title: string;
  credits: number | string;
  requirement_blocks: string[];
  score: number;
  score_by_occupation?: Record<string, number>;
  similarity_by_occupation?: Record<string, number>;
  scoring_method?: ScoringMethod;
  /** `met` is absent on saved searches (it would reveal courses taken). */
  prerequisites?: { code: string; met?: boolean }[];
}

/** One chosen career's own ranking: course codes, best match for that career first. */
export interface RoleSet {
  soc_code: string;
  title: string;
  courses: string[];
}

export interface RecommendResponse {
  session_id: string;
  search_id?: string | null;
  catalog?: string;
  model?: string;
  scoring_method?: ScoringMethod;
  occupations: Occupation[];
  recommendations: Recommendation[];
  unmatched: { code: string; requirement_blocks?: string[] }[];
  candidate_count?: number;
  /** Absent on searches saved before per-role ranking. */
  roles?: RoleSet[];
  /** The joint plan for 2+ careers. */
  combined?: { courses: string[] };
}

export interface Evidence {
  id: string;
  kind: "course" | "career" | "note" | "skill_match" | string;
  text: string;
  label?: string;
  course_code?: string;
  soc_code?: string;
}

export interface ExplainResponse {
  session_id: string;
  answer: string;
  citations: string[];
  unknown_citations: string[];
  grounded: boolean;
  evidence: Evidence[];
  model?: string;
}

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
  sources?: Evidence[] | null;
}

export type Priority = "Finish sooner" | "Close skill gaps";

/** The preferences captured when Search was pressed (same shape as the Streamlit prefs). */
export interface PlanPrefs {
  filename: string;
  careers: Occupation[];
  credits: number;
  include_summer: boolean;
  priority: Priority;
}

/** POST /plan: built per request from the audit in this page's session; never saved. */
export interface PlanCourse {
  code: string;
  title: string;
  credits: number;
  credit_label: string | null;
  /** Planned courses this one waits for. */
  after: string[];
  /** Taken courses that meet one of its requirements (every option of a "one of"). */
  satisfied_by: string[];
}

export interface PlanTerm {
  term: string;
  credits: number;
  courses: PlanCourse[];
}

export interface Sequence {
  credit_limit: number;
  summer_limit: number | null;
  terms: PlanTerm[];
  unscheduled: string[];
  not_in_catalog: string[];
  /** Courses the newer audit no longer needs (reopened searches). */
  skipped: string[];
  /** Requirements neither done nor planned: one course from each list. */
  checks: { code: string; needs: string[][] }[];
}

/** One important career skill (O*NET importance 3+) and the courses that cover it. */
export interface SkillEntry {
  skill: string;
  kind: "skill" | "knowledge";
  importance: number;
  level: number | null;
  careers: string[];
  target: "Basic" | "Intermediate" | "Advanced";
  courses_needed: number;
  /** Taken courses covering it. */
  covered_by: string[];
  /** Planned courses covering it. */
  planned_by: string[];
  current: string;
}

/** A degree-eligible course that would cover a missing skill. */
export interface SkillSwap {
  code: string;
  title: string;
  concept: string;
  /** The planned course it would replace; null when it fits in the open credits. */
  replaces: string | null;
  rule: string;
}

export interface SkillGaps {
  available: boolean;
  missing: (SkillEntry & { swap: SkillSwap | null })[];
  covered_by_plan: SkillEntry[];
  already_covered: SkillEntry[];
  skills_considered: number;
  skills_covered: number;
  courses_counted: string[];
  courses_without_syllabus: string[];
}

/** Why a course is in a career's plan. */
export interface PlanPick {
  code: string;
  credits: number;
  reason: "required" | "rule" | "prerequisite" | "free_elective";
  /** The still-needed rule it fills (its DegreeWorks block). */
  rule: string | null;
  /** Skills it brings up to the career's level. */
  closes: string[];
  /** For a prerequisite: the planned course that needs it. */
  for?: string;
}

export interface PlanRequirement {
  block: string;
  text: string;
  still?: number;
  unit?: "classes" | "credits";
  reason?: string;
}

export interface PlanDetails {
  session_id: string;
  sequence: Sequence;
  picks: PlanPick[];
  credits: { remaining: number; planned: number; open: number };
  /** Rules this plan does not meet, and rules that could not be read. */
  unfilled: PlanRequirement[];
  unreadable: PlanRequirement[];
  skill_gaps: SkillGaps;
}

export interface AppConfig {
  chat_mode: "explain" | "chat";
  accounts_enabled: boolean;
  google_enabled: boolean;
  email_enabled: boolean;
}

export interface User {
  id: string;
  email: string;
  display_name: string | null;
  email_verified: boolean;
  has_password: boolean;
  google_linked: boolean;
  created_at: string | null;
}

export interface SavedSearch {
  id: string;
  soc_codes: string[];
  prefs: Partial<Omit<PlanPrefs, "filename">>;
  message_count: number;
  created_at: string;
  recommendation?: RecommendResponse | null;
}

export interface RestoreResponse {
  search: SavedSearch & { recommendation: RecommendResponse | null };
  messages: ChatMessage[];
}

export interface ActivityEvent {
  id: number;
  event: string;
  detail: Record<string, unknown>;
  ip: string | null;
  user_agent: string | null;
  created_at: string;
}

export interface ConceptNode {
  id: string;
  label: string;
  type: string;
  status: "verified" | "inferred" | string;
  occurrences: number;
}

export interface ConceptEdge {
  id: string;
  source: string;
  target: string;
  predicate: string;
  order_evidence: string | null;
  flags: string | null;
}

export interface ConceptMap {
  course: string;
  nodes: ConceptNode[];
  edges: ConceptEdge[];
}
