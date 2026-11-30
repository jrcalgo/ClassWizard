import { create } from "zustand";

import type { Audit, ChatMessage, Occupation, PlanPrefs, Priority, RecommendResponse } from "@/api/types";
import { MAX_CAREERS } from "@/lib/plan";

/** What the canvas shows after Search. Null until the first search. */
export interface Plan {
  prefs: PlanPrefs;
  recommendation: RecommendResponse | null;
  recommendError: string | null;
  searchId: string | null;
  /** A reopened saved search: no audit is stored, so questions wait for a re-upload. */
  needsAudit?: boolean;
}

interface PlanState {
  // Layout
  menuOpen: boolean;
  resultsOpen: boolean;
  conceptCourse: string | null; // open concept-map dialog (folder key, e.g. ITSC_3160)
  conceptOpen: boolean;

  // Search form
  pendingFile: File | null; // chosen but not uploaded yet
  fileRemoved: boolean; // X pressed on an uploaded file: show the drop box, keep results
  selectedCareers: Record<string, string>; // soc_code -> title
  credits: number;
  includeSummer: boolean;
  priority: Priority;

  // Audit session (Redis-backed on the server)
  sessionId: string | null;
  audit: Audit | null;
  filename: string | null;

  // Results
  plan: Plan | null;
  /** Role boxes open in the graph (soc codes); any number at once. */
  expandedRoles: string[];
  /** Courses shown per role (soc code -> count); DEFAULT_ROLE_COUNT when absent. */
  roleCounts: Record<string, number>;
  /**
   * The person has arranged the graph (opened or closed a role, changed a count,
   * panned or zoomed): stop fitting it to the screen until the next search.
   */
  graphViewLocked: boolean;
  messages: ChatMessage[];
  searching: boolean;
  replying: boolean;

  setMenuOpen: (open: boolean) => void;
  toggleMenu: () => void;
  setResultsOpen: (open: boolean) => void;
  openConceptMap: (course: string | null) => void;
  closeConceptMap: () => void;
  setPendingFile: (file: File | null) => void;
  toggleCareer: (career: Occupation, checked: boolean) => void;
  setSelectedCareers: (careers: Occupation[]) => void;
  setCredits: (credits: number) => void;
  setIncludeSummer: (value: boolean) => void;
  setPriority: (priority: Priority) => void;
  setAuditSession: (session: { sessionId: string; audit: Audit; filename: string | null }) => void;
  setFileRemoved: (value: boolean) => void;
  /** A new plan resets the graph view; `keepView` keeps it (same search, audit re-uploaded). */
  setPlan: (plan: Plan | null, options?: { keepView?: boolean }) => void;
  setRoleExpanded: (soc: string, open: boolean) => void;
  setExpandedRoles: (socs: string[]) => void;
  lockGraphView: () => void;
  setRoleCount: (soc: string, count: number) => void;
  setMessages: (messages: ChatMessage[]) => void;
  appendMessage: (message: ChatMessage) => void;
  setSearching: (value: boolean) => void;
  setReplying: (value: boolean) => void;
  /** The audit expired or was discarded: drop everything that depended on it. */
  clearAudit: () => void;
}

export const usePlanStore = create<PlanState>((set) => ({
  menuOpen: true,
  resultsOpen: typeof window === "undefined" ? true : window.innerWidth >= 1024,
  conceptCourse: null,
  conceptOpen: false,

  pendingFile: null,
  fileRemoved: false,
  selectedCareers: {},
  credits: 15,
  includeSummer: true,
  priority: "Finish sooner",

  sessionId: null,
  audit: null,
  filename: null,

  plan: null,
  expandedRoles: [],
  roleCounts: {},
  graphViewLocked: false,
  messages: [],
  searching: false,
  replying: false,

  setMenuOpen: (menuOpen) => set({ menuOpen }),
  toggleMenu: () => set((s) => ({ menuOpen: !s.menuOpen })),
  setResultsOpen: (resultsOpen) => set({ resultsOpen }),
  openConceptMap: (conceptCourse) => set({ conceptCourse, conceptOpen: true }),
  closeConceptMap: () => set({ conceptOpen: false }),
  setPendingFile: (pendingFile) => set({ pendingFile }),
  toggleCareer: (career, checked) =>
    set((s) => {
      const next = { ...s.selectedCareers };
      if (checked) {
        if (Object.keys(next).length >= MAX_CAREERS) return s;
        next[career.soc_code] = career.title;
      } else {
        delete next[career.soc_code];
      }
      return { selectedCareers: next };
    }),
  setSelectedCareers: (careers) =>
    set({
      selectedCareers: Object.fromEntries(careers.slice(0, MAX_CAREERS).map((c) => [c.soc_code, c.title])),
    }),
  setCredits: (credits) => set({ credits }),
  setIncludeSummer: (includeSummer) => set({ includeSummer }),
  setPriority: (priority) => set({ priority }),
  setAuditSession: ({ sessionId, audit, filename }) => set({ sessionId, audit, filename, fileRemoved: false }),
  setFileRemoved: (fileRemoved) => set({ fileRemoved }),
  setPlan: (plan, options) =>
    set(() => {
      if (options?.keepView) return { plan };
      const careers = plan?.prefs.careers ?? [];
      // A single role opens straight away; several start collapsed.
      return {
        plan,
        roleCounts: {},
        graphViewLocked: false,
        expandedRoles: careers.length === 1 ? [careers[0].soc_code] : [],
      };
    }),
  setRoleExpanded: (soc, open) =>
    set((s) => ({
      graphViewLocked: true,
      expandedRoles: open
        ? s.expandedRoles.includes(soc)
          ? s.expandedRoles
          : [...s.expandedRoles, soc]
        : s.expandedRoles.filter((code) => code !== soc),
    })),
  setExpandedRoles: (expandedRoles) => set({ expandedRoles, graphViewLocked: true }),
  lockGraphView: () => set({ graphViewLocked: true }),
  setRoleCount: (soc, count) =>
    set((s) => ({ graphViewLocked: true, roleCounts: { ...s.roleCounts, [soc]: Math.max(1, count) } })),
  setMessages: (messages) => set({ messages }),
  appendMessage: (message) => set((s) => ({ messages: [...s.messages, message] })),
  setSearching: (searching) => set({ searching }),
  setReplying: (replying) => set({ replying }),
  clearAudit: () =>
    set({
      sessionId: null,
      audit: null,
      filename: null,
      fileRemoved: false,
      plan: null,
      expandedRoles: [],
      roleCounts: {},
      graphViewLocked: false,
      messages: [],
      replying: false,
    }),
}));

export function selectedCareerList(selected: Record<string, string>): Occupation[] {
  return Object.entries(selected).map(([soc_code, title]) => ({ soc_code, title }));
}
