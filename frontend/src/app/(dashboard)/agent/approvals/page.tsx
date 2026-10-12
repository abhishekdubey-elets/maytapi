'use client';

import Link from 'next/link';
import { useEffect, useState } from 'react';
import { useInfiniteQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { Check, Clock, ExternalLink, ShieldCheck, X } from 'lucide-react';
import { toast } from 'sonner';
import { api } from '@/lib/api';
import type { AgentApproval, ApprovalDecision } from '@/lib/agent-types';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Card } from '@/components/ui/card';
import { Dialog } from '@/components/ui/dialog';
import { EmptyState, PageHeader, PageLoader } from '@/components/ui/misc';
import { cn, formatDate } from '@/lib/utils';
import {
  AgentStatusBadge,
  JsonView,
  QueryError,
  ReadOnlyNotice,
  useAgentPerms,
  useMutationError,
} from '@/components/agent/shared';

const TABS = ['pending', 'executed', 'approved', 'rejected', 'failed', 'expired', 'cancelled', 'all'] as const;
type Tab = (typeof TABS)[number];

function useNow(intervalMs = 1000) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), intervalMs);
    return () => clearInterval(t);
  }, [intervalMs]);
  return now;
}

function countdown(expiresAt: string, now: number): string {
  const ms = new Date(expiresAt).getTime() - now;
  if (ms <= 0) return 'expired';
  const s = Math.floor(ms / 1000);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  return h > 0 ? `${h}h ${m}m` : `${m}:${String(sec).padStart(2, '0')}`;
}

export default function AgentApprovalsPage() {
  const qc = useQueryClient();
  const { canApprove } = useAgentPerms();
  const onError = useMutationError('approve');
  const [tab, setTab] = useState<Tab>('pending');
  const [confirming, setConfirming] = useState<AgentApproval | null>(null);
  const now = useNow();

  const q = useInfiniteQuery({
    queryKey: ['agent', 'approvals', tab],
    queryFn: ({ pageParam }) => api.agent.approvals({ status: tab === 'all' ? undefined : tab, cursor: pageParam, limit: 50 }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => (last.has_more ? last.next_cursor ?? undefined : undefined),
    refetchInterval: tab === 'pending' ? 10_000 : false,
  });
  const rows = q.data?.pages.flatMap((p) => p.data) ?? [];

  function done(d: ApprovalDecision) {
    if (d.ok) toast.success(d.message);
    else toast.error(d.message);
    setConfirming(null);
    qc.invalidateQueries({ queryKey: ['agent', 'approvals'] });
    qc.invalidateQueries({ queryKey: ['agent', 'stats'] });
  }

  const approve = useMutation({ mutationFn: (id: string) => api.agent.approve(id), onSuccess: done, onError });
  const reject = useMutation({ mutationFn: (id: string) => api.agent.reject(id), onSuccess: done, onError });

  return (
    <div>
      <PageHeader
        title="Approvals"
        description="High-risk actions the agent wants to take wait here for a human decision"
      />
      {!canApprove && <ReadOnlyNotice what="approve or reject actions" cap="approve" />}

      <div className="mb-4 flex gap-1 overflow-x-auto rounded-lg bg-muted p-1 scrollbar-thin">
        {TABS.map((t) => (
          <button
            key={t}
            onClick={() => setTab(t)}
            className={cn(
              'shrink-0 rounded-md px-4 py-1.5 text-sm font-medium capitalize transition-colors',
              tab === t ? 'bg-card shadow-sm' : 'text-muted-foreground hover:text-foreground',
            )}
          >
            {t}
          </button>
        ))}
      </div>

      {q.isLoading ? (
        <PageLoader />
      ) : q.error ? (
        <QueryError error={q.error} onRetry={() => q.refetch()} />
      ) : rows.length === 0 ? (
        <EmptyState
          icon={<ShieldCheck className="h-8 w-8" />}
          title={tab === 'pending' ? 'Nothing waiting for approval' : `No ${tab === 'all' ? '' : `${tab} `}approvals`}
          description={tab === 'pending' ? 'When the agent attempts a high-risk action, it will appear here.' : undefined}
        />
      ) : (
        <div className="space-y-3">
          {rows.map((a) => {
            const pending = a.status === 'pending';
            const left = countdown(a.expires_at, now);
            const expired = left === 'expired';
            return (
              <Card key={a.id} className="p-5">
                <div className="flex flex-wrap items-start justify-between gap-4">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-sm font-medium">{a.tool_name}</span>
                      <AgentStatusBadge status={a.status} />
                      <Badge tone="muted">requested by {a.requester_role}</Badge>
                      <Badge tone="default" className="font-mono">
                        code {a.code}
                      </Badge>
                      {pending && (
                        <Badge tone={expired ? 'muted' : 'warning'}>
                          <Clock className="h-3 w-3" /> {expired ? 'expired' : `expires in ${left}`}
                        </Badge>
                      )}
                    </div>
                    <p className="mt-2 text-sm">{a.summary}</p>
                    <div className="mt-2 space-y-1">
                      <JsonView label="Arguments" value={a.arguments} defaultOpen={pending} />
                      {a.result != null && <JsonView label="Result" value={a.result} />}
                    </div>
                    <div className="mt-2 flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
                      <span>Requested {formatDate(a.created_at)}</span>
                      {a.decided_at && (
                        <span>
                          Decided {formatDate(a.decided_at)}
                          {a.decided_by && <> by {a.decided_by}</>}
                        </span>
                      )}
                      {a.run_id && (
                        <Link href={`/agent/runs/${a.run_id}`} className="inline-flex items-center gap-1 text-primary hover:underline">
                          Run <ExternalLink className="h-3 w-3" />
                        </Link>
                      )}
                      {a.conversation_id && (
                        <Link
                          href={`/agent/conversations/${a.conversation_id}`}
                          className="inline-flex items-center gap-1 text-primary hover:underline"
                        >
                          Conversation <ExternalLink className="h-3 w-3" />
                        </Link>
                      )}
                    </div>
                  </div>
                  {pending && (
                    <div className="flex shrink-0 gap-2">
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={!canApprove || expired}
                        loading={reject.isPending && reject.variables === a.id}
                        onClick={() => reject.mutate(a.id)}
                      >
                        <X className="h-4 w-4" /> Reject
                      </Button>
                      <Button size="sm" disabled={!canApprove || expired} onClick={() => setConfirming(a)}>
                        <Check className="h-4 w-4" /> Approve
                      </Button>
                    </div>
                  )}
                </div>
              </Card>
            );
          })}
          {q.hasNextPage && (
            <div className="flex justify-center">
              <Button size="sm" variant="outline" loading={q.isFetchingNextPage} onClick={() => q.fetchNextPage()}>
                Load more
              </Button>
            </div>
          )}
        </div>
      )}

      <Dialog
        open={!!confirming}
        onClose={() => setConfirming(null)}
        title="Approve this action?"
        description="The agent will execute the tool with the arguments below immediately."
      >
        {confirming && (
          <div className="space-y-4">
            <div className="rounded-md border border-border p-3">
              <p className="font-mono text-sm font-medium">{confirming.tool_name}</p>
              <p className="mt-1 text-sm text-muted-foreground">{confirming.summary}</p>
              <pre className="mt-2 max-h-48 overflow-auto rounded bg-muted/40 p-2 font-mono text-[11px] scrollbar-thin">
                {JSON.stringify(confirming.arguments, null, 2)}
              </pre>
            </div>
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setConfirming(null)}>
                Cancel
              </Button>
              <Button loading={approve.isPending} onClick={() => approve.mutate(confirming.id)}>
                <Check className="h-4 w-4" /> Approve &amp; execute
              </Button>
            </div>
          </div>
        )}
      </Dialog>
    </div>
  );
}
