'use client';

import Link from 'next/link';
import { useState } from 'react';
import { useInfiniteQuery } from '@tanstack/react-query';
import { Activity } from 'lucide-react';
import { api } from '@/lib/api';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Card } from '@/components/ui/card';
import { Table, THead, TR, TH, TD } from '@/components/ui/table';
import { EmptyState, PageHeader, PageLoader } from '@/components/ui/misc';
import { formatDate, formatNumber } from '@/lib/utils';
import {
  AgentStatusBadge,
  QueryError,
  formatCost,
  formatLatency,
  selectCls,
  useDevices,
} from '@/components/agent/shared';

const STATUSES = ['running', 'completed', 'awaiting_approval', 'limit_reached', 'failed'];

export default function AgentRunsPage() {
  const [status, setStatus] = useState('');
  const [deviceId, setDeviceId] = useState('');
  const devices = useDevices();

  const q = useInfiniteQuery({
    queryKey: ['agent', 'runs', status, deviceId],
    queryFn: ({ pageParam }) =>
      api.agent.runs({ status: status || undefined, device_id: deviceId || undefined, cursor: pageParam, limit: 50 }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => (last.has_more ? last.next_cursor ?? undefined : undefined),
    refetchInterval: 15_000,
  });
  const rows = q.data?.pages.flatMap((p) => p.data) ?? [];

  return (
    <div>
      <PageHeader
        title="Runs"
        description="Every agent execution with its status, model, token usage, cost and latency"
        action={
          <div className="flex flex-wrap gap-2">
            <select value={status} onChange={(e) => setStatus(e.target.value)} className={selectCls} aria-label="Status">
              <option value="">All statuses</option>
              {STATUSES.map((s) => (
                <option key={s} value={s}>
                  {s.replace(/_/g, ' ')}
                </option>
              ))}
            </select>
            <select value={deviceId} onChange={(e) => setDeviceId(e.target.value)} className={selectCls} aria-label="Device">
              <option value="">All devices</option>
              {devices.data?.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                </option>
              ))}
            </select>
          </div>
        }
      />

      {q.isLoading ? (
        <PageLoader />
      ) : q.error ? (
        <QueryError error={q.error} onRetry={() => q.refetch()} />
      ) : rows.length === 0 ? (
        <EmptyState icon={<Activity className="h-8 w-8" />} title="No runs" description="Agent runs appear here as the agent handles messages or playground chats." />
      ) : (
        <Card>
          <Table>
            <THead>
              <TR>
                <TH>Started</TH>
                <TH>Status</TH>
                <TH>Source</TH>
                <TH>Model</TH>
                <TH>Steps / tools</TH>
                <TH>Tokens</TH>
                <TH>Cost</TH>
                <TH>Latency</TH>
              </TR>
            </THead>
            <tbody>
              {rows.map((r) => (
                <TR key={r.id}>
                  <TD>
                    <Link href={`/agent/runs/${r.id}`} className="font-medium hover:text-primary">
                      {formatDate(r.started_at)}
                    </Link>
                  </TD>
                  <TD>
                    <AgentStatusBadge status={r.status} />
                  </TD>
                  <TD>
                    <Badge tone="muted">{r.source}</Badge>
                  </TD>
                  <TD className="font-mono text-xs text-muted-foreground">{r.model}</TD>
                  <TD className="text-muted-foreground">
                    {r.steps_count} / {r.tool_calls_count}
                  </TD>
                  <TD className="text-muted-foreground">{formatNumber(r.total_tokens)}</TD>
                  <TD className="text-muted-foreground">{formatCost(r.estimated_cost)}</TD>
                  <TD className="text-muted-foreground">{formatLatency(r.latency_ms)}</TD>
                </TR>
              ))}
            </tbody>
          </Table>
          {q.hasNextPage && (
            <div className="flex justify-center border-t border-border p-3">
              <Button size="sm" variant="outline" loading={q.isFetchingNextPage} onClick={() => q.fetchNextPage()}>
                Load more
              </Button>
            </div>
          )}
        </Card>
      )}
    </div>
  );
}
