'use client';

import Link from 'next/link';
import { Bot, Wrench, AlertCircle, ExternalLink } from 'lucide-react';
import type { AgentRun, AgentStep, AgentToolCall } from '@/lib/agent-types';
import { Badge } from '@/components/ui/badge';
import { formatDate, formatNumber } from '@/lib/utils';
import { AgentStatusBadge, JsonView, RiskBadge, formatCost, formatLatency } from './shared';

/** Compact header row: status, model, tokens, cost, latency. */
export function RunMeta({ run }: { run: AgentRun }) {
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
      <AgentStatusBadge status={run.status} />
      <Badge tone="muted">{run.source}</Badge>
      <span className="font-mono">
        {run.provider}/{run.model}
      </span>
      <span>{formatNumber(run.total_tokens)} tokens</span>
      <span>
        ({formatNumber(run.input_tokens)} in / {formatNumber(run.output_tokens)} out)
      </span>
      <span>{formatCost(run.estimated_cost)}</span>
      <span>{formatLatency(run.latency_ms)}</span>
    </div>
  );
}

/** Ordered execution steps: "step_type + summary". Execution metadata only. */
export function StepsList({ steps }: { steps: AgentStep[] }) {
  if (!steps.length) return <p className="text-xs text-muted-foreground">No steps recorded.</p>;
  const ordered = [...steps].sort((a, b) => a.step_index - b.step_index);
  return (
    <ol className="space-y-1.5">
      {ordered.map((s) => (
        <li key={s.id} className="flex gap-3 text-sm">
          <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-muted text-[10px] font-medium text-muted-foreground">
            {s.step_index + 1}
          </span>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <code className="rounded bg-primary/10 px-1.5 py-0.5 text-[11px] font-medium text-primary">{s.step_type}</code>
              <span className="break-words">{s.summary}</span>
            </div>
            {(s.input_tokens > 0 || s.output_tokens > 0 || s.latency_ms != null) && (
              <p className="mt-0.5 text-[11px] text-muted-foreground">
                {s.input_tokens + s.output_tokens > 0 && `${formatNumber(s.input_tokens + s.output_tokens)} tokens · `}
                {formatLatency(s.latency_ms)}
              </p>
            )}
          </div>
        </li>
      ))}
    </ol>
  );
}

export function ToolCallsList({ calls }: { calls: AgentToolCall[] }) {
  if (!calls.length) return null;
  return (
    <div className="space-y-2">
      {calls.map((c) => (
        <div key={c.id} className="rounded-md border border-border bg-background/60 p-3">
          <div className="flex flex-wrap items-center gap-2">
            <Wrench className="h-3.5 w-3.5 text-muted-foreground" />
            <span className="font-mono text-sm font-medium">{c.tool_name}</span>
            <RiskBadge risk={c.risk_level} />
            <AgentStatusBadge status={c.status} />
            <span className="ml-auto text-[11px] text-muted-foreground">{formatLatency(c.latency_ms)}</span>
          </div>
          {c.error && <p className="mt-2 text-xs text-destructive">{c.error}</p>}
          <div className="mt-2 space-y-1">
            <JsonView label="Arguments" value={c.arguments} />
            {c.result != null && <JsonView label="Result" value={c.result} />}
          </div>
        </div>
      ))}
    </div>
  );
}

/** Full run card used in the conversation timeline and run detail views. */
export function RunCard({
  run,
  steps,
  toolCalls,
  showLink = true,
}: {
  run: AgentRun;
  steps: AgentStep[];
  toolCalls: AgentToolCall[];
  showLink?: boolean;
}) {
  return (
    <div className="rounded-lg border border-primary/30 bg-primary/[0.03] p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-sm font-medium">
          <Bot className="h-4 w-4 text-primary" /> Agent run
          <span className="text-xs font-normal text-muted-foreground">{formatDate(run.started_at)}</span>
        </div>
        {showLink && (
          <Link href={`/agent/runs/${run.id}`} className="inline-flex items-center gap-1 text-xs text-primary hover:underline">
            Details <ExternalLink className="h-3 w-3" />
          </Link>
        )}
      </div>
      <RunMeta run={run} />
      <div className="mt-4">
        <p className="mb-2 text-xs font-medium uppercase text-muted-foreground">Steps</p>
        <StepsList steps={steps} />
      </div>
      {toolCalls.length > 0 && (
        <div className="mt-4">
          <p className="mb-2 text-xs font-medium uppercase text-muted-foreground">Tool calls</p>
          <ToolCallsList calls={toolCalls} />
        </div>
      )}
      {run.error && (
        <div className="mt-4 flex items-start gap-2 rounded-md border border-destructive/30 bg-destructive/10 p-3 text-xs text-destructive">
          <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span className="break-words">{run.error}</span>
        </div>
      )}
    </div>
  );
}
