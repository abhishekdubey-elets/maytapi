'use client';

import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft, Ban, Bot, Pause, Play, ShieldCheck, User, UserRound } from 'lucide-react';
import { toast } from 'sonner';
import { api } from '@/lib/api';
import type { AgentContact, AgentConversation, ContactUpdate, TimelineMessage } from '@/lib/agent-types';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Card } from '@/components/ui/card';
import { Dialog } from '@/components/ui/dialog';
import { EmptyState, PageLoader, Spinner } from '@/components/ui/misc';
import { cn, formatDate, formatNumber } from '@/lib/utils';
import { RunCard } from '@/components/agent/run-detail';
import {
  AgentStatusBadge,
  QueryError,
  selectCls,
  shortJid,
  useAgentPerms,
  useMutationError,
} from '@/components/agent/shared';

const PAUSE_OPTIONS = [
  { minutes: 30, label: '30 minutes' },
  { minutes: 60, label: '1 hour' },
  { minutes: 240, label: '4 hours' },
  { minutes: 1440, label: '24 hours' },
  { minutes: 10080, label: '7 days' },
];

export default function ConversationTimelinePage() {
  const { id } = useParams<{ id: string }>();
  const timeline = useQuery({
    queryKey: ['agent', 'timeline', id],
    queryFn: () => api.agent.timeline(id),
    refetchInterval: 10_000,
  });

  if (timeline.isLoading) return <PageLoader />;
  if (timeline.error || !timeline.data) {
    return (
      <div>
        <BackLink />
        <QueryError error={timeline.error} onRetry={() => timeline.refetch()} />
      </div>
    );
  }

  const { conversation: conv, items } = timeline.data;

  return (
    <div>
      <BackLink />
      <div className="mb-6 flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <h1 className="truncate text-2xl font-semibold tracking-tight">{conv.contact_name || shortJid(conv.chat_jid)}</h1>
          <div className="mt-1 flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
            <span className="font-mono text-xs">{shortJid(conv.chat_jid)}</span>
            <AgentStatusBadge status={conv.status} />
            <span>{formatNumber(conv.message_count)} messages</span>
            {conv.title && <span>· {conv.title}</span>}
          </div>
          {conv.summary && <p className="mt-2 max-w-2xl text-sm text-muted-foreground">{conv.summary}</p>}
        </div>
        <ContactControls conversation={conv} />
      </div>

      {items.length === 0 ? (
        <EmptyState icon={<Bot className="h-8 w-8" />} title="Nothing here yet" description="No messages or agent runs recorded." />
      ) : (
        <Card className="space-y-4 bg-muted/20 p-4 md:p-6">
          {items.map((item) =>
            item.type === 'message' ? (
              <TimelineBubble key={`m-${item.message.id}`} m={item.message} />
            ) : (
              <RunCard key={`r-${item.run.id}`} run={item.run} steps={item.steps} toolCalls={item.tool_calls} />
            ),
          )}
        </Card>
      )}
    </div>
  );
}

function BackLink() {
  return (
    <Link href="/agent/conversations" className="mb-4 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
      <ArrowLeft className="h-4 w-4" /> Conversations
    </Link>
  );
}

function TimelineBubble({ m }: { m: TimelineMessage }) {
  const out = m.direction === 'outbound';
  return (
    <div className={cn('flex', out ? 'justify-end' : 'justify-start')}>
      <div className="max-w-[75%]">
        <div
          className={cn(
            'mb-1 flex items-center gap-1 text-[11px] text-muted-foreground',
            out ? 'justify-end' : 'justify-start',
          )}
        >
          {out ? (
            m.from_agent ? (
              <>
                <Bot className="h-3 w-3" /> Agent reply
              </>
            ) : (
              <>
                <UserRound className="h-3 w-3" /> Human reply
              </>
            )
          ) : (
            <>
              <User className="h-3 w-3" /> Customer
            </>
          )}
        </div>
        <div
          className={cn(
            'rounded-2xl px-3 py-2 text-sm shadow-sm',
            out
              ? m.from_agent
                ? 'rounded-br-sm bg-primary text-primary-foreground'
                : 'rounded-br-sm bg-emerald-600 text-white'
              : 'rounded-bl-sm border border-border bg-card',
          )}
        >
          <p className="whitespace-pre-wrap break-words">{m.text || `[${m.type}]`}</p>
          <div
            className={cn(
              'mt-1 flex items-center justify-end gap-1 text-[10px]',
              out ? 'text-white/70' : 'text-muted-foreground',
            )}
          >
            {formatDate(m.created_at)}
            {out && <span>· {m.status}</span>}
          </div>
        </div>
      </div>
    </div>
  );
}

/** Find the contact by paging /agent/contacts for the conversation's device (there is no GET-by-id). */
async function findContact(conv: AgentConversation): Promise<AgentContact | null> {
  let cursor: string | undefined;
  for (let i = 0; i < 10; i++) {
    const page = await api.agent.contacts({ device_id: conv.device_id, limit: 200, cursor });
    const hit = page.data.find((c) => c.id === conv.contact_id);
    if (hit) return hit;
    if (!page.has_more || !page.next_cursor) return null;
    cursor = page.next_cursor;
  }
  return null;
}

function ContactControls({ conversation }: { conversation: AgentConversation }) {
  const qc = useQueryClient();
  const { canWrite } = useAgentPerms();
  const onError = useMutationError('write');
  const [pauseOpen, setPauseOpen] = useState(false);
  const [minutes, setMinutes] = useState(60);
  const key = ['agent', 'contact', conversation.contact_id];

  const contact = useQuery({ queryKey: key, queryFn: () => findContact(conversation), retry: false });

  const update = useMutation({
    mutationFn: (body: ContactUpdate) => api.agent.updateContact(conversation.contact_id, body),
    onSuccess: (c, body) => {
      qc.setQueryData(key, c);
      qc.invalidateQueries({ queryKey: ['agent', 'contacts'] });
      setPauseOpen(false);
      if (body.is_blocked !== undefined) toast.success(body.is_blocked ? 'Contact blocked' : 'Contact unblocked');
      else toast.success(body.pause_minutes === 0 ? 'Agent resumed for this contact' : 'Agent paused for this contact');
    },
    onError,
  });

  if (contact.isLoading) return <Spinner className="text-muted-foreground" />;

  const c = contact.data;
  const paused = !!c?.paused_until && new Date(c.paused_until).getTime() > Date.now();
  const disabled = !canWrite || update.isPending;

  return (
    <div className="flex flex-col items-end gap-2">
      <div className="flex flex-wrap items-center justify-end gap-2">
        {c?.is_blocked && <Badge tone="destructive">blocked</Badge>}
        {paused && (
          <Badge tone="warning" title={c?.pause_reason ?? undefined}>
            paused until {formatDate(c!.paused_until)}
          </Badge>
        )}
        {c && !c.is_blocked && !paused && (
          <Badge tone="success">
            <ShieldCheck className="h-3 w-3" /> agent active
          </Badge>
        )}
      </div>
      <div className="flex flex-wrap justify-end gap-2">
        {paused ? (
          <Button size="sm" variant="outline" disabled={disabled} onClick={() => update.mutate({ pause_minutes: 0 })}>
            <Play className="h-4 w-4" /> Resume agent
          </Button>
        ) : (
          <Button size="sm" variant="outline" disabled={disabled} onClick={() => setPauseOpen(true)}>
            <Pause className="h-4 w-4" /> Pause agent
          </Button>
        )}
        <Button
          size="sm"
          variant={c?.is_blocked ? 'outline' : 'ghost'}
          disabled={disabled}
          onClick={() => update.mutate({ is_blocked: !c?.is_blocked })}
        >
          <Ban className={cn('h-4 w-4', !c?.is_blocked && 'text-destructive')} /> {c?.is_blocked ? 'Unblock' : 'Block'}
        </Button>
      </div>

      <Dialog
        open={pauseOpen}
        onClose={() => setPauseOpen(false)}
        title="Pause the agent for this contact"
        description="The agent stops replying to this contact so a human can take over. It resumes automatically afterwards."
      >
        <div className="space-y-4">
          <select value={minutes} onChange={(e) => setMinutes(Number(e.target.value))} className={`${selectCls} w-full`}>
            {PAUSE_OPTIONS.map((o) => (
              <option key={o.minutes} value={o.minutes}>
                {o.label}
              </option>
            ))}
          </select>
          <Button className="w-full" loading={update.isPending} onClick={() => update.mutate({ pause_minutes: minutes })}>
            <Pause className="h-4 w-4" /> Pause
          </Button>
        </div>
      </Dialog>
    </div>
  );
}
