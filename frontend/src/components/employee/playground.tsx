"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BriefcaseBusiness,
  Check,
  ExternalLink,
  MessageSquareText,
  RotateCcw,
  Send,
  ShieldAlert,
  Wrench,
  X,
} from "lucide-react";
import { toast } from "sonner";
import { api } from "@/lib/api";
import type {
  EmployeePlaygroundApproval,
  EmployeePlaygroundReply,
} from "@/lib/employee-types";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { Spinner } from "@/components/ui/misc";
import { cn } from "@/lib/utils";

interface Entry {
  role: string;
  content: string;
  meta?: EmployeePlaygroundReply;
}

const KEY = ["employee", "playground"];

function errorText(e: unknown): string {
  return (e as { message?: string })?.message ?? "Something went wrong";
}

/** Chat with the AI employee in the browser - same agent, tools, permissions and approvals as on WhatsApp. */
export function EmployeePlayground({ enabled }: { enabled: boolean }) {
  const qc = useQueryClient();
  const history = useQuery({
    queryKey: KEY,
    queryFn: api.employee.playgroundHistory,
  });
  const [entries, setEntries] = useState<Entry[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [text, setText] = useState("");
  const [decided, setDecided] = useState<Record<string, string>>({});
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (history.data && !loaded) {
      setEntries(
        history.data.map((m) => ({ role: m.role, content: m.content })),
      );
      setLoaded(true);
    }
  }, [history.data, loaded]);

  useEffect(() => {
    scrollRef.current?.scrollTo({
      top: scrollRef.current.scrollHeight,
      behavior: "smooth",
    });
  }, [entries.length]);

  const send = useMutation({
    mutationFn: (message: string) => api.employee.playground(message),
    onMutate: (message) => {
      setEntries((e) => [...e, { role: "user", content: message }]);
      setText("");
    },
    onSuccess: (out) => {
      setEntries((e) => [
        ...e,
        { role: "assistant", content: out.reply, meta: out },
      ]);
      qc.invalidateQueries({ queryKey: ["agent"] });
    },
    onError: (e, message) => {
      setEntries((prev) => prev.slice(0, -1));
      setText(message);
      toast.error(errorText(e));
    },
  });

  const decide = useMutation({
    mutationFn: ({
      id,
      decision,
    }: {
      id: string;
      decision: "approve" | "reject";
    }) => api.employee.decide(id, decision),
    onSuccess: (out, { id }) => {
      setDecided((d) => ({ ...d, [id]: out.status }));
      setEntries((e) => [...e, { role: "assistant", content: out.message }]);
      qc.invalidateQueries({ queryKey: ["agent"] });
    },
    onError: (e) => toast.error(errorText(e)),
  });

  const reset = useMutation({
    mutationFn: api.employee.playgroundReset,
    onSuccess: () => {
      setEntries([]);
      setDecided({});
      qc.invalidateQueries({ queryKey: KEY });
    },
    onError: (e) => toast.error(errorText(e)),
  });

  function submit(e: React.FormEvent) {
    e.preventDefault();
    const m = text.trim();
    if (!m || send.isPending) return;
    send.mutate(m);
  }

  return (
    <Card className="flex flex-col">
      <CardHeader>
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <CardTitle className="flex items-center gap-2">
              <BriefcaseBusiness className="h-5 w-5" /> Playground
            </CardTitle>
            <CardDescription className="mt-1.5">
              Talk to the AI employee here instead of WhatsApp. It acts as{" "}
              <strong>you</strong>, with your permissions.
            </CardDescription>
          </div>
          <Button
            size="sm"
            variant="ghost"
            onClick={() => reset.mutate()}
            disabled={!entries.length || send.isPending || reset.isPending}
          >
            <RotateCcw className="h-4 w-4" /> Reset
          </Button>
        </div>
        <div className="flex items-start gap-2 rounded-md border border-amber-500/30 bg-amber-500/10 p-2 text-xs text-amber-600 dark:text-amber-400">
          <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>
            Actions are real: reads use live data, and changes (sending
            messages, campaigns, webhooks…) really happen. Risky actions wait
            for your Approve.
          </span>
        </div>
      </CardHeader>
      <CardContent className="flex flex-1 flex-col">
        <div
          ref={scrollRef}
          className="h-[420px] space-y-3 overflow-y-auto rounded-md border border-border bg-muted/20 p-4 scrollbar-thin"
        >
          {history.isLoading && (
            <div className="flex h-full items-center justify-center">
              <Spinner />
            </div>
          )}
          {!history.isLoading && entries.length === 0 && !send.isPending && (
            <div className="flex h-full flex-col items-center justify-center text-center text-sm text-muted-foreground">
              <BriefcaseBusiness className="mb-2 h-8 w-8" />
              Try “which devices are connected?”, “show today’s message stats”
              or “what can you do?”
            </div>
          )}
          {entries.map((e, i) => (
            <Bubble
              key={i}
              entry={e}
              decided={
                e.meta?.approval ? decided[e.meta.approval.id] : undefined
              }
              deciding={decide.isPending}
              onDecide={(id, decision) => decide.mutate({ id, decision })}
            />
          ))}
          {send.isPending && (
            <div className="flex justify-start">
              <div className="flex items-center gap-2 rounded-2xl rounded-bl-sm border border-border bg-card px-3 py-2 text-sm text-muted-foreground">
                <Spinner className="h-3.5 w-3.5" /> AI employee is working…
              </div>
            </div>
          )}
        </div>
        <form onSubmit={submit} className="mt-3 flex items-center gap-2">
          <Input
            value={text}
            onChange={(e) => setText(e.target.value)}
            maxLength={4000}
            placeholder={
              enabled
                ? "Ask the AI employee…"
                : "Enable the AI employee in Organization settings first"
            }
            disabled={!enabled}
          />
          <Button
            type="submit"
            size="icon"
            disabled={!enabled || !text.trim()}
            loading={send.isPending}
            aria-label="Send"
          >
            {!send.isPending && <Send className="h-4 w-4" />}
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}

function Bubble({
  entry,
  decided,
  deciding,
  onDecide,
}: {
  entry: Entry;
  decided?: string;
  deciding: boolean;
  onDecide: (id: string, decision: "approve" | "reject") => void;
}) {
  const user = entry.role === "user";
  const m = entry.meta;
  return (
    <div className={cn("flex", user ? "justify-end" : "justify-start")}>
      <div className="max-w-[85%] space-y-1.5">
        <div
          className={cn(
            "rounded-2xl px-3 py-2 text-sm shadow-sm",
            user
              ? "rounded-br-sm bg-primary text-primary-foreground"
              : "rounded-bl-sm border border-border bg-card",
          )}
        >
          <p className="whitespace-pre-wrap break-words">
            {entry.content || (
              <span className="italic text-muted-foreground">(no reply)</span>
            )}
          </p>
        </div>
        {m && (m.tools_used.length > 0 || m.run_id) && (
          <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">
            {m.tools_used.map((t) => (
              <Badge key={t} tone="muted" className="font-mono">
                <Wrench className="h-3 w-3" /> {t}
              </Badge>
            ))}
            {m.run_id && (
              <Link
                href={`/agent/runs/${m.run_id}`}
                className="inline-flex items-center gap-1 text-primary hover:underline"
              >
                View run <ExternalLink className="h-3 w-3" />
              </Link>
            )}
          </div>
        )}
        {m?.approval &&
          (m.approval.kind === "send_message" && m.approval.details ? (
            <SendConfirm
              approval={m.approval}
              decided={decided}
              deciding={deciding}
              onDecide={onDecide}
            />
          ) : (
            <div className="space-y-2 rounded-md border border-amber-500/30 bg-amber-500/10 p-3 text-xs">
              <div className="flex items-start gap-2 text-amber-600 dark:text-amber-400">
                <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                <span>
                  <span className="font-medium">Approval needed</span> ·{" "}
                  <span className="font-mono">{m.approval.tool}</span>
                  <span className="block text-foreground">
                    {m.approval.summary}
                  </span>
                </span>
              </div>
              {decided ? (
                <Badge tone={decided === "executed" ? "success" : "default"}>
                  {decided}
                </Badge>
              ) : (
                <div className="flex gap-2">
                  <Button
                    size="sm"
                    onClick={() => onDecide(m.approval!.id, "approve")}
                    disabled={deciding}
                  >
                    <Check className="h-4 w-4" /> Approve
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => onDecide(m.approval!.id, "reject")}
                    disabled={deciding}
                  >
                    <X className="h-4 w-4" /> Reject
                  </Button>
                </div>
              )}
            </div>
          ))}
      </div>
    </div>
  );
}

/** Outgoing WhatsApp message: shows exactly what will be sent; Send stays disabled until the box is ticked. */
function SendConfirm({
  approval,
  decided,
  deciding,
  onDecide,
}: {
  approval: EmployeePlaygroundApproval;
  decided?: string;
  deciding: boolean;
  onDecide: (id: string, decision: "approve" | "reject") => void;
}) {
  const [checked, setChecked] = useState(false);
  const d = approval.details!;
  return (
    <div className="space-y-3 rounded-md border border-primary/30 bg-card p-3 text-sm shadow-sm">
      <div className="flex items-center gap-2 font-medium">
        <MessageSquareText className="h-4 w-4 text-primary" /> Send this
        WhatsApp message?
      </div>
      <dl className="grid grid-cols-[auto,1fr] gap-x-3 gap-y-1 text-xs">
        <dt className="text-muted-foreground">To</dt>
        <dd>
          {d.name ? (
            <>
              <span className="font-medium">{d.name}</span>{" "}
              <span className="font-mono text-muted-foreground">{d.to}</span>
            </>
          ) : (
            <span className="font-mono">{d.to}</span>
          )}
          {!d.known && (
            <span className="mt-0.5 block text-amber-600 dark:text-amber-400">
              ⚠️ This number isn&apos;t in your chats — make sure it&apos;s
              right.
            </span>
          )}
        </dd>
        {d.device && (
          <>
            <dt className="text-muted-foreground">From</dt>
            <dd>{d.device}</dd>
          </>
        )}
      </dl>
      <p className="whitespace-pre-wrap break-words rounded-md border border-border bg-muted/40 p-2 text-sm">
        {d.text}
      </p>
      {decided ? (
        <Badge tone={decided === "executed" ? "success" : "default"}>
          {decided === "executed"
            ? "Sent"
            : decided === "rejected"
              ? "Not sent"
              : decided}
        </Badge>
      ) : (
        <>
          <label className="flex items-start gap-2 text-xs">
            <input
              type="checkbox"
              className="mt-0.5"
              checked={checked}
              onChange={(e) => setChecked(e.target.checked)}
              disabled={deciding}
            />
            <span>
              I&apos;ve checked the recipient and the message. Send it from my
              WhatsApp.
            </span>
          </label>
          <div className="flex gap-2">
            <Button
              size="sm"
              onClick={() => onDecide(approval.id, "approve")}
              disabled={!checked || deciding}
            >
              <Send className="h-4 w-4" /> Send
            </Button>
            <Button
              size="sm"
              variant="outline"
              onClick={() => onDecide(approval.id, "reject")}
              disabled={deciding}
            >
              <X className="h-4 w-4" /> Don&apos;t send
            </Button>
          </div>
          <p className="text-[11px] text-muted-foreground">
            Nothing is sent until you press Send. Expires{" "}
            {new Date(approval.expires_at).toLocaleTimeString()}.
          </p>
        </>
      )}
    </div>
  );
}
