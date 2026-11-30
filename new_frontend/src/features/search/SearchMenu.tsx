import { FileText, History, Search, Search as SearchIcon, Upload, X } from "lucide-react";
import { useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";

import { useMe, useOccupations, useSearches } from "@/api/queries";
import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@/components/ui/accordion";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { RadioGroup, RadioPill } from "@/components/ui/radio-group";
import { Slider } from "@/components/ui/slider";
import { Spinner } from "@/components/ui/spinner";
import { useRestoreSearch } from "@/features/history/useRestore";
import { filterGroups, groupCount } from "@/lib/careers";
import { MAX_CAREERS, auditSummary } from "@/lib/plan";
import { cn, formatDateTime } from "@/lib/utils";
import { usePlanStore } from "@/state/planStore";
import type { Occupation, Priority } from "@/api/types";

import { useRunSearch } from "./useRunSearch";

function Step({ n, title, children }: { n: number; title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-2.5">
      <h3 className="text-sm font-bold">
        <span className="text-green">{n}</span> · {title}
      </h3>
      {children}
    </section>
  );
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function AuditUpload() {
  const pendingFile = usePlanStore((s) => s.pendingFile);
  const filename = usePlanStore((s) => s.filename);
  const fileRemoved = usePlanStore((s) => s.fileRemoved);
  const setPendingFile = usePlanStore((s) => s.setPendingFile);
  const setFileRemoved = usePlanStore((s) => s.setFileRemoved);
  const input = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);

  const accept = (file: File | undefined) => {
    if (!file) return;
    if (file.type !== "application/pdf" && !file.name.toLowerCase().endsWith(".pdf")) return;
    setPendingFile(file);
  };

  // The chosen or uploaded file replaces the drop box; X brings the drop box back.
  const uploaded = !pendingFile && filename && !fileRemoved ? filename : null;
  const card = pendingFile
    ? { name: pendingFile.name, detail: `${formatSize(pendingFile.size)} · ready, press Search` }
    : uploaded
      ? { name: uploaded, detail: "Uploaded" }
      : null;

  return (
    <div>
      <input
        ref={input}
        type="file"
        accept="application/pdf,.pdf"
        className="hidden"
        onChange={(e) => {
          accept(e.target.files?.[0]);
          e.target.value = "";
        }}
      />
      {card ? (
        <div className="flex items-center gap-3 rounded-zone border-2 border-green/50 bg-green/5 px-3 py-3" data-testid="audit-file">
          <FileText className="h-8 w-8 shrink-0 text-green" />
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-semibold" title={card.name}>
              {card.name}
            </p>
            <p className="text-xs text-muted">{card.detail}</p>
          </div>
          <Button
            variant="ghost"
            size="icon"
            className="h-8 w-8 shrink-0"
            aria-label={`Remove ${card.name}`}
            title="Remove file"
            onClick={() => (pendingFile ? setPendingFile(null) : setFileRemoved(true))}
          >
            <X />
          </Button>
        </div>
      ) : (
        <div
          role="button"
          tabIndex={0}
          aria-label="DegreeWorks audit (PDF)"
          onClick={() => input.current?.click()}
          onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && input.current?.click()}
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            accept(e.dataTransfer.files[0]);
          }}
          className={cn(
            "flex cursor-pointer flex-col items-center gap-1.5 rounded-zone border-2 border-dashed bg-card-alt px-3 py-4 text-center text-sm transition-colors hover:border-green",
            dragging && "border-green bg-green/10",
          )}
        >
          <Upload className="h-5 w-5 text-green" />
          <span className="font-semibold">Drop your DegreeWorks PDF or browse</span>
          <span className="text-xs text-muted">Kept for this page only. Your audit is never saved, even when signed in.</span>
        </div>
      )}
    </div>
  );
}

function CareerOption({ occupation, full }: { occupation: Occupation; full: boolean }) {
  const checked = usePlanStore((s) => Boolean(s.selectedCareers[occupation.soc_code]));
  const toggleCareer = usePlanStore((s) => s.toggleCareer);
  const id = `occ_${occupation.soc_code}`;
  return (
    <div className={cn("flex items-start gap-2 rounded-md px-1.5 py-1", checked && "bg-selection/15")}>
      <Checkbox
        id={id}
        checked={checked}
        disabled={!checked && full}
        onCheckedChange={(v) => toggleCareer(occupation, v === true)}
        className="mt-0.5"
      />
      <label htmlFor={id} className={cn("cursor-pointer text-sm leading-5", !checked && full && "opacity-50")}>
        {occupation.title}
      </label>
    </div>
  );
}

function pickedIn(list: Occupation[] | undefined, selected: Record<string, string>): number {
  return (list ?? []).filter((o) => selected[o.soc_code]).length;
}

function GroupLabel({ name, count, picked }: { name: string; count: number; picked: number }) {
  return (
    <span>
      {name} ({count})
      {picked > 0 && <span className="ml-1.5 text-xs font-bold text-green">· {picked} selected</span>}
    </span>
  );
}

export function CareerMenu() {
  const { data, isLoading, error } = useOccupations();
  const selected = usePlanStore((s) => s.selectedCareers);
  const toggleCareer = usePlanStore((s) => s.toggleCareer);
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState<string[]>([]);
  const count = Object.keys(selected).length;
  const full = count >= MAX_CAREERS;

  const groups = useMemo(() => filterGroups(data?.groups ?? [], query), [data, query]);
  const searching = query.trim().length > 0;
  // While searching, every group with a match is open; otherwise the user decides.
  const openValue = searching
    ? groups.flatMap((g) => [g.name, ...(g.subgroups ?? []).map((s) => `${g.name}/${s.name}`)])
    : open;

  if (isLoading)
    return (
      <div className="flex items-center gap-2 text-sm text-muted">
        <Spinner /> Loading careers…
      </div>
    );
  if (error || !data) return <p className="text-sm text-danger">Occupations are unavailable.</p>;

  const total = data.groups.reduce((n, g) => n + groupCount(g), 0);
  const matches = groups.reduce((n, g) => n + groupCount(g), 0);

  return (
    <div className="space-y-2">
      {count > 0 && (
        <ul className="flex flex-wrap gap-1.5" aria-label="Selected careers">
          {Object.entries(selected).map(([soc, title]) => (
            <li key={soc}>
              <span className="inline-flex max-w-full items-center gap-1 rounded-full bg-selection py-0.5 pl-2.5 pr-1 text-xs font-medium text-on-selection">
                <span className="truncate">{title}</span>
                <button
                  type="button"
                  aria-label={`Remove ${title}`}
                  className="rounded-full p-0.5 hover:bg-white/20"
                  onClick={() => toggleCareer({ soc_code: soc, title }, false)}
                >
                  <X className="h-3 w-3" />
                </button>
              </span>
            </li>
          ))}
        </ul>
      )}
      <div className="relative">
        <SearchIcon className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted" />
        <Input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={`Search ${total.toLocaleString()} careers`}
          aria-label="Search careers"
          className="h-9 pl-8"
        />
      </div>
      {searching && (
        <p className="text-xs text-muted" aria-live="polite">
          {matches === 0 ? "No careers match." : `${matches} matching career${matches === 1 ? "" : "s"}`}
        </p>
      )}
      <Accordion
        type="multiple"
        value={openValue}
        onValueChange={(v) => !searching && setOpen(v)}
        className="space-y-1.5"
      >
        {groups.map((group) => (
          <AccordionItem key={group.name} value={group.name}>
            <AccordionTrigger>
              <GroupLabel
                name={group.name}
                count={groupCount(group)}
                picked={
                  group.subgroups
                    ? group.subgroups.reduce((n, s) => n + pickedIn(s.occupations, selected), 0)
                    : pickedIn(group.occupations, selected)
                }
              />
            </AccordionTrigger>
            <AccordionContent className="space-y-1">
              {group.subgroups ? (
                <Accordion
                  type="multiple"
                  value={openValue}
                  onValueChange={(v) => !searching && setOpen(v)}
                  className="space-y-1"
                >
                  {group.subgroups.map((sub) => (
                    <AccordionItem key={sub.name} value={`${group.name}/${sub.name}`} className="bg-card">
                      <AccordionTrigger className="py-1.5 text-[13px]">
                        <GroupLabel name={sub.name} count={sub.occupations.length} picked={pickedIn(sub.occupations, selected)} />
                      </AccordionTrigger>
                      <AccordionContent className="space-y-1">
                        {sub.occupations.map((o) => (
                          <CareerOption key={o.soc_code} occupation={o} full={full} />
                        ))}
                      </AccordionContent>
                    </AccordionItem>
                  ))}
                </Accordion>
              ) : (
                (group.occupations ?? []).map((o) => <CareerOption key={o.soc_code} occupation={o} full={full} />)
              )}
            </AccordionContent>
          </AccordionItem>
        ))}
      </Accordion>
      <p className="text-xs text-muted">
        {count} career(s) selected{full ? ` · up to ${MAX_CAREERS}` : ""}
      </p>
    </div>
  );
}

function Preferences() {
  const credits = usePlanStore((s) => s.credits);
  const includeSummer = usePlanStore((s) => s.includeSummer);
  const priority = usePlanStore((s) => s.priority);
  const setCredits = usePlanStore((s) => s.setCredits);
  const setIncludeSummer = usePlanStore((s) => s.setIncludeSummer);
  const setPriority = usePlanStore((s) => s.setPriority);
  return (
    <div className="space-y-4">
      <div>
        <div className="flex items-center justify-between">
          <Label htmlFor="credits">Credits per semester</Label>
          <span className="text-sm font-bold tabular-nums text-green">{credits}</span>
        </div>
        <Slider
          id="credits"
          aria-label="Credits per semester"
          min={3}
          max={18}
          step={1}
          value={[credits]}
          onValueChange={([v]) => setCredits(v)}
        />
        <div className="flex justify-between text-[11px] text-muted">
          <span>3</span>
          <span>18</span>
        </div>
      </div>
      <div className="flex items-center gap-2">
        <Checkbox id="summer" checked={includeSummer} onCheckedChange={(v) => setIncludeSummer(v === true)} />
        <Label htmlFor="summer" className="cursor-pointer font-medium">
          Include summer terms
        </Label>
      </div>
      <div className="space-y-2">
        <Label>Priority</Label>
        <RadioGroup
          value={priority}
          onValueChange={(v) => setPriority(v as Priority)}
          className="flex flex-wrap gap-2"
          aria-label="Priority"
        >
          <RadioPill value="Finish sooner">Finish sooner</RadioPill>
          <RadioPill value="Close skill gaps">Close skill gaps</RadioPill>
        </RadioGroup>
      </div>
    </div>
  );
}

function RecentSearches() {
  const { data: user } = useMe();
  const { data: searches } = useSearches(Boolean(user), 5);
  const restore = useRestoreSearch();
  const [busy, setBusy] = useState<string | null>(null);
  if (!user) return null;
  return (
    <section className="space-y-2 border-t pt-4">
      <div className="flex items-center justify-between">
        <h3 className="flex items-center gap-1.5 text-sm font-bold">
          <History className="h-4 w-4 text-green" /> Recent searches
        </h3>
        <Link to="/account/history" className="text-xs font-semibold text-link hover:underline">
          View all
        </Link>
      </div>
      {!searches?.length ? (
        <p className="text-xs text-muted">Your searches will appear here.</p>
      ) : (
        <ul className="space-y-1">
          {searches.map((s) => (
            <li key={s.id}>
              <button
                type="button"
                disabled={busy !== null}
                onClick={async () => {
                  setBusy(s.id);
                  await restore(s.id);
                  setBusy(null);
                }}
                className="flex w-full items-start gap-2 rounded-md px-2 py-1.5 text-left text-sm hover:bg-card-alt disabled:opacity-60"
              >
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-medium">
                    {(s.prefs.careers ?? []).map((c) => c.title).join(", ") || s.soc_codes.join(", ")}
                  </span>
                  <span className="block text-xs text-muted">{formatDateTime(s.created_at)}</span>
                </span>
                {busy === s.id && <Spinner className="mt-0.5" />}
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export function SearchMenu() {
  const open = usePlanStore((s) => s.menuOpen);
  const audit = usePlanStore((s) => s.audit);
  const searching = usePlanStore((s) => s.searching);
  const runSearch = useRunSearch();

  return (
    <aside
      id="search-menu"
      aria-label="Search preferences"
      aria-hidden={!open}
      className={cn(
        "h-full shrink-0 overflow-hidden border-r bg-card transition-[width] duration-200 ease-out",
        open ? "w-full sm:w-[340px]" : "w-0 border-r-0",
        // On phones the menu covers the canvas instead of squeezing it.
        "absolute inset-y-0 left-0 z-30 sm:static",
      )}
    >
      <div className={cn("flex h-full w-full flex-col sm:w-[340px]", !open && "invisible")}>
        <div className="min-h-0 flex-1 space-y-5 overflow-y-auto p-4">
          <Step n={1} title="Upload your audit">
            <AuditUpload />
          </Step>
          <Step n={2} title="Choose target careers">
            <CareerMenu />
          </Step>
          <Step n={3} title="Set your preferences">
            <Preferences />
          </Step>
          {audit && <p className="rounded-btn border border-green/40 bg-green/10 p-3 text-xs leading-5">{auditSummary(audit)}</p>}
          <RecentSearches />
        </div>
        <div className="shrink-0 border-t bg-card p-4">
          <Button className="w-full" size="lg" onClick={() => void runSearch()} disabled={searching}>
            {searching ? <Spinner /> : <Search />}
            {searching ? "Searching…" : "Search"}
          </Button>
        </div>
      </div>
    </aside>
  );
}
