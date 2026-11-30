import { ChevronDown, ChevronUp, FileUp, MessageSquareText, SendHorizontal } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";

import type { ChatMessage } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Spinner } from "@/components/ui/spinner";
import { cn } from "@/lib/utils";
import { usePlanStore } from "@/state/planStore";

import { useContinueWithAudit } from "@/features/history/useRestore";

import { MAX_QUESTION, useSendMessage } from "./useSendMessage";

function Sources({ sources }: { sources: NonNullable<ChatMessage["sources"]> }) {
  const [open, setOpen] = useState(false);
  return (
    <Collapsible open={open} onOpenChange={setOpen} className="mt-2">
      <CollapsibleTrigger className="flex items-center gap-1 text-xs font-semibold text-link hover:underline">
        {open ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
        Sources ({sources.length})
      </CollapsibleTrigger>
      <CollapsibleContent>
        <ul className="mt-1.5 space-y-1.5 border-l-2 border-green/40 pl-3 text-xs">
          {sources.map((source) => (
            <li key={source.id}>
              {source.kind === "skill_match" && source.label && <strong className="block">{source.label}</strong>}
              <strong>[{source.id}]</strong> {source.text}
            </li>
          ))}
        </ul>
      </CollapsibleContent>
    </Collapsible>
  );
}

function Bubble({ message }: { message: ChatMessage }) {
  const mine = message.role === "user";
  return (
    <div className={cn("flex", mine ? "justify-end" : "justify-start")}>
      <div
        className={cn(
          "max-w-[min(48rem,90%)] rounded-card px-3.5 py-2.5 text-sm",
          mine ? "bg-selection text-on-selection" : "border bg-card-alt",
        )}
      >
        <div className="cw-markdown">
          <ReactMarkdown>{message.content}</ReactMarkdown>
        </div>
        {!mine && message.sources && message.sources.length > 0 && <Sources sources={message.sources} />}
      </div>
    </div>
  );
}

interface ChatDockProps {
  collapsed: boolean;
  /** At the tall size: the arrow points down and shrinks the chat back. */
  expanded: boolean;
  onToggleSize: () => void;
}

/** Shown on a reopened saved search: no audit is stored, so ask for the PDF again. */
function AuditNeeded() {
  const continueWithAudit = useContinueWithAudit();
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  return (
    <div className="flex flex-wrap items-center gap-2 border-t bg-gold/10 px-3 py-2 text-sm" role="status">
      <FileUp className="h-4 w-4 shrink-0 text-gold" />
      <span className="flex-1">Upload your DegreeWorks PDF to continue this conversation.</span>
      <input
        ref={input}
        type="file"
        accept="application/pdf,.pdf"
        className="hidden"
        aria-label="Upload DegreeWorks PDF to continue"
        onChange={async (e) => {
          const file = e.target.files?.[0];
          e.target.value = "";
          if (!file) return;
          setBusy(true);
          await continueWithAudit(file);
          setBusy(false);
        }}
      />
      <Button size="sm" onClick={() => input.current?.click()} disabled={busy}>
        {busy ? <Spinner /> : <FileUp />} Upload PDF
      </Button>
    </div>
  );
}

export function ChatDock({ collapsed, expanded, onToggleSize }: ChatDockProps) {
  const messages = usePlanStore((s) => s.messages);
  const replying = usePlanStore((s) => s.replying);
  const needsAudit = usePlanStore((s) => Boolean(s.plan?.needsAudit));
  const send = useSendMessage();
  const [draft, setDraft] = useState("");
  const scroller = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = scroller.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages.length, replying, collapsed]);

  const submit = () => {
    const text = draft.trim();
    if (!text || replying || needsAudit) return;
    setDraft("");
    void send(text);
  };

  return (
    <section aria-label="Plan assistant" className="flex h-full flex-col border-t bg-card">
      <header className="flex h-10 shrink-0 items-center gap-2 px-3">
        <MessageSquareText className="h-4 w-4 text-green" />
        <h2 className="text-sm font-bold">Plan assistant</h2>
        {replying && collapsed && <Spinner className="text-muted" />}
        <Button
          variant="ghost"
          size="icon"
          className="ml-auto h-7 w-7"
          onClick={onToggleSize}
          aria-label={expanded ? "Shrink chat" : "Expand chat"}
          title={expanded ? "Shrink chat" : "Expand chat"}
          data-state={expanded ? "expanded" : "normal"}
        >
          {expanded ? <ChevronDown /> : <ChevronUp />}
        </Button>
      </header>
      {!collapsed && (
        <>
          <div ref={scroller} className="min-h-0 flex-1 space-y-3 overflow-y-auto px-3 pb-3" aria-live="polite">
            {messages.map((message, i) => (
              <Bubble key={i} message={message} />
            ))}
            {replying && (
              <div className="flex items-center gap-2 text-sm text-muted">
                <Spinner /> Finding the evidence and writing an answer…
              </div>
            )}
          </div>
          {needsAudit && <AuditNeeded />}
          <form
            className="flex shrink-0 items-end gap-2 border-t p-2.5"
            onSubmit={(e) => {
              e.preventDefault();
              submit();
            }}
          >
            <textarea
              value={draft}
              onChange={(e) => setDraft(e.target.value.slice(0, MAX_QUESTION))}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  submit();
                }
              }}
              rows={1}
              disabled={needsAudit}
              placeholder={needsAudit ? "Upload your PDF to ask more questions" : "Ask about this plan"}
              aria-label="Ask about this plan"
              className="max-h-28 min-h-10 flex-1 resize-none rounded-btn border bg-bg px-3 py-2 text-sm outline-none placeholder:text-muted/70 focus-visible:ring-2 focus-visible:ring-green"
            />
            <Button type="submit" size="icon" className="h-10 w-10" disabled={!draft.trim() || replying || needsAudit} aria-label="Send">
              <SendHorizontal />
            </Button>
          </form>
        </>
      )}
    </section>
  );
}
