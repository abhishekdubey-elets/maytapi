'use client';

import Link from 'next/link';
import { useState } from 'react';
import { useInfiniteQuery } from '@tanstack/react-query';
import { MessagesSquare } from 'lucide-react';
import { api } from '@/lib/api';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Table, THead, TR, TH, TD } from '@/components/ui/table';
import { EmptyState, PageHeader, PageLoader } from '@/components/ui/misc';
import { formatDate, formatNumber, relativeTime } from '@/lib/utils';
import { AgentStatusBadge, QueryError, selectCls, shortJid, useDevices } from '@/components/agent/shared';

export default function AgentConversationsPage() {
  const [status, setStatus] = useState('');
  const [deviceId, setDeviceId] = useState('');
  const devices = useDevices();
  const deviceName = (id: string) => devices.data?.find((d) => d.id === id)?.name ?? id.slice(0, 8);

  const q = useInfiniteQuery({
    queryKey: ['agent', 'conversations', status, deviceId],
    queryFn: ({ pageParam }) =>
      api.agent.conversations({ status: status || undefined, device_id: deviceId || undefined, cursor: pageParam, limit: 50 }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => (last.has_more ? last.next_cursor ?? undefined : undefined),
    refetchInterval: 15_000,
  });
  const rows = q.data?.pages.flatMap((p) => p.data) ?? [];

  return (
    <div>
      <PageHeader
        title="Conversations"
        description="Chats the agent has handled, with the full execution timeline for each"
        action={
          <div className="flex flex-wrap gap-2">
            <select value={status} onChange={(e) => setStatus(e.target.value)} className={selectCls} aria-label="Status">
              <option value="">All statuses</option>
              <option value="active">Active</option>
              <option value="archived">Archived</option>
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
        <EmptyState
          icon={<MessagesSquare className="h-8 w-8" />}
          title="No conversations yet"
          description="Once the agent is enabled and receives WhatsApp messages, conversations appear here."
        />
      ) : (
        <Card>
          <Table>
            <THead>
              <TR>
                <TH>Contact</TH>
                <TH>Title</TH>
                <TH>Device</TH>
                <TH>Status</TH>
                <TH>Messages</TH>
                <TH>Last message</TH>
              </TR>
            </THead>
            <tbody>
              {rows.map((c) => (
                <TR key={c.id} className="cursor-pointer">
                  <TD>
                    <Link href={`/agent/conversations/${c.id}`} className="block">
                      <p className="font-medium hover:text-primary">{c.contact_name || shortJid(c.chat_jid)}</p>
                      <p className="font-mono text-[11px] text-muted-foreground">{shortJid(c.chat_jid)}</p>
                    </Link>
                  </TD>
                  <TD className="max-w-[280px]">
                    <Link href={`/agent/conversations/${c.id}`} className="block truncate text-muted-foreground">
                      {c.title || c.summary || '—'}
                    </Link>
                  </TD>
                  <TD className="text-muted-foreground">{deviceName(c.device_id)}</TD>
                  <TD>
                    <AgentStatusBadge status={c.status} />
                  </TD>
                  <TD className="text-muted-foreground">{formatNumber(c.message_count)}</TD>
                  <TD className="text-muted-foreground" title={formatDate(c.last_message_at)}>
                    {relativeTime(c.last_message_at)}
                  </TD>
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
