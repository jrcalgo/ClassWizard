import { useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";
import { toast } from "sonner";

import { ApiError } from "@/api/client";
import { restoreSearch, uploadAudit } from "@/api/endpoints";
import { keys } from "@/api/queries";
import type { PlanPrefs } from "@/api/types";
import { enrichFromAudit, uploadErrorMessage } from "@/lib/plan";
import { usePlanStore } from "@/state/planStore";

/**
 * Reopen a saved search: careers, preferences, recommended courses and chat.
 * Accounts never store the audit, so the plan opens with `needsAudit` set and
 * new questions wait until the PDF is uploaded again.
 */
export function useRestoreSearch() {
  const queryClient = useQueryClient();
  return useCallback(
    async (searchId: string) => {
      try {
        const data = await restoreSearch(searchId);
        const store = usePlanStore.getState();
        const saved = data.search.prefs ?? {};
        const prefs: PlanPrefs = {
          filename: "your audit",
          careers: saved.careers ?? [],
          credits: saved.credits ?? 15,
          include_summer: saved.include_summer ?? true,
          priority: saved.priority ?? "Finish sooner",
        };
        // The audit of the previous page is unrelated to this saved search.
        store.clearAudit();
        store.setPendingFile(null);
        store.setSelectedCareers(prefs.careers);
        store.setCredits(prefs.credits);
        store.setIncludeSummer(prefs.include_summer);
        store.setPriority(prefs.priority);
        store.setPlan({
          prefs,
          recommendation: data.search.recommendation,
          recommendError: data.search.recommendation ? null : "Recommendations were not saved for this search.",
          searchId: data.search.id,
          needsAudit: true,
        });
        store.setMessages(data.messages.map(({ role, content, sources }) => ({ role, content, sources })));
        void queryClient.invalidateQueries({ queryKey: keys.activity });
        return true;
      } catch (error) {
        toast.error(error instanceof ApiError ? error.detail : "The search could not be restored.");
        return false;
      }
    },
    [queryClient],
  );
}

/**
 * Continue a reopened search with a freshly uploaded audit. Only the audit is
 * sent; ranking is not re-run, so the saved recommendations stay as they were.
 */
export function useContinueWithAudit() {
  return useCallback(async (file: File) => {
    const store = usePlanStore.getState();
    if (!store.plan) return false;
    try {
      const payload = await uploadAudit(file, null);
      const current = usePlanStore.getState();
      current.setAuditSession({ sessionId: payload.session_id, audit: payload.audit, filename: file.name });
      current.setPendingFile(null);
      const plan = current.plan;
      if (plan) {
        current.setPlan(
          {
            ...plan,
            prefs: { ...plan.prefs, filename: file.name },
            recommendation: plan.recommendation ? enrichFromAudit(plan.recommendation, payload.audit) : null,
            needsAudit: false,
          },
          { keepView: true },
        );
      }
      toast.success("Audit loaded. You can keep asking questions.");
      return true;
    } catch (error) {
      toast.error(uploadErrorMessage(error));
      return false;
    }
  }, []);
}
