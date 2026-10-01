'use client';

import Link from 'next/link';
import { useEffect, useRef, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Send, RotateCcw, Bot, ShieldAlert, ExternalLink, Wrench } from 'lucide-react';
import { api } from '@/lib/api';
import type { ContactRole, PlaygroundOut, PlaygroundTurn } from '@/lib/agent-types';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Input, Label } from '@/components/ui/input';
import { Badge } from '@/components/ui/badge';
import { Spinner } from '@/components/ui/misc';
import { cn } from '@/lib/utils';
import { AgentStatusBadge, selectCls, useAgentPerms, useDevices, useMutationError } from './shared';

interface ChatEntry extends PlaygroundTurn {
  meta?: PlaygroundOut;
}

const MAX_HISTORY = 20;

export function Playground() {
  const qc = useQueryClient();
  const { canWrite } = useAgentPerms();
  const onError = useMutationError('write');
  const devices = useDevices();
  const [deviceId, setDeviceId] = useState('');
  const [role, setRole] = useState<ContactRole>('customer');
  const [entries, setEntries] = useState<ChatEntry[]>([]);
  const [text, setText] = useState('');
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: 'smooth' });
  }, [entries.length]);

  const send = useMutation({
    mutationFn: (message: string) =>
      api.agent.playground({
        message,
        history: entries.slice(-MAX_HISTORY).map(({ role: r, content }) => ({ role: r, content })),
        device_id: deviceId || null,
        role,
      }),
    onMutate: (message) => {
      setEntries((e) => [...e, { role: 'user', content: message }]);
      setText('');
    },
    onSuccess: (out) => {
      setEntries((e) => [...e, { role: 'assistant', content: out.reply, meta: out }]);
      qc.invalidateQueries({ queryKey: ['agent', 'stats'] });
      qc.invalidateQueries({ queryKey: ['agent', 'runs'] });
      if (out.approval_id) qc.invalidateQueries({ queryKey: ['agent', 'approvals'] });
    },
    onError: (e, message) => {
      // Drop the optimistic user turn so history stays consistent, and give the text back.
      setEntries((prev) => prev.slice(0, -1));
      setText(message);
      onError(e);
    },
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
            <CardTitle>Playground</CardTitle>
            <CardDescription className="mt-1.5">
              Chat with the agent using its real config, tools and knowledge. Nothing is sent over WhatsApp.
            </CardDescription>
          </div>
          <Button size="sm" variant="ghost" onClick={() => setEntries([])} disabled={!entries.length || send.isPending}>
            <RotateCcw className="h-4 w-4" /> Reset
          </Button>
        </div>
        <div className="grid gap-3 pt-2 sm:grid-cols-2">
          <div className="space-y-1.5">
            <Label className="text-xs text-muted-foreground">Device (config to use)</Label>
            <select value={deviceId} onChange={(e) => setDeviceId(e.target.value)} className={`${selectCls} h-9 w-full`}>
              <option value="">Org default</option>
              {devices.data?.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                </option>
              ))}
            </select>
          </div>
          <div className="space-y-1.5">
            <Label className="text-xs text-muted-foreground">Chat as</Label>
            <select value={role} onChange={(e) => setRole(e.target.value as ContactRole)} className={`${selectCls} h-9 w-full`}>
              <option value="customer">Customer</option>
              <option value="operator">Operator (staff)</option>
            </select>
          </div>
        </div>
      </CardHeader>
      <CardContent className="flex flex-1 flex-col">
        <div ref={scrollRef} className="h-[420px] space-y-3 overflow-y-auto rounded-md border border-border bg-muted/20 p-4 scrollbar-thin">
          {entries.length === 0 && !send.isPending && (
            <div className="flex h-full flex-col items-center justify-center text-center text-sm text-muted-foreground">
              <Bot className="mb-2 h-8 w-8" />
              Send a message to test how your agent responds.
            </div>
          )}
          {entries.map((e, i) => (
            <PlaygroundBubble key={i} entry={e} />
          ))}
          {send.isPending && (
            <div className="flex justify-start">
              <div className="flex items-center gap-2 rounded-2xl rounded-bl-sm border border-border bg-card px-3 py-2 text-sm text-muted-foreground">
                <Spinner className="h-3.5 w-3.5" /> Agent is working…
              </div>
            </div>
          )}
        </div>
        <form onSubmit={submit} className="mt-3 flex items-center gap-2">
          <Input
            value={text}
            onChange={(e) => setText(e.target.value)}
            maxLength={4000}
            placeholder={canWrite ? 'Type a message…' : 'Requires agent:write permission'}
            disabled={!canWrite}
          />
          <Button type="submit" size="icon" disabled={!canWrite || !text.trim()} loading={send.isPending} aria-label="Send">
            {!send.isPending && <Send className="h-4 w-4" />}
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}

function PlaygroundBubble({ entry }: { entry: ChatEntry }) {
  const user = entry.role === 'user';
  const m = entry.meta;
  return (
    <div className={cn('flex', user ? 'justify-end' : 'justify-start')}>
      <div className="max-w-[85%] space-y-1.5">
        <div
          className={cn(
            'rounded-2xl px-3 py-2 text-sm shadow-sm',
            user ? 'rounded-br-sm bg-primary text-primary-foreground' : 'rounded-bl-sm border border-border bg-card',
          )}
        >
          <p className="whitespace-pre-wrap break-words">
            {entry.content || <span className="italic text-muted-foreground">(no reply)</span>}
          </p>
        </div>
        {m && (
          <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">
            <AgentStatusBadge status={m.status} />
            {m.tools_used.map((t) => (
              <Badge key={t} tone="muted" className="font-mono">
                <Wrench className="h-3 w-3" /> {t}
              </Badge>
            ))}
            <Link href={`/agent/runs/${m.run_id}`} className="inline-flex items-center gap-1 text-primary hover:underline">
              View run <ExternalLink className="h-3 w-3" />
            </Link>
          </div>
        )}
        {m?.approval_id && (
          <div className="flex items-start gap-2 rounded-md border border-amber-500/30 bg-amber-500/10 p-2 text-xs text-amber-600 dark:text-amber-400">
            <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            <span>
              This action needs human approval.{' '}
              <Link href="/agent/approvals" className="font-medium underline">
                Review in Approvals
              </Link>
            </span>
          </div>
        )}
      </div>
    </div>
  );
}
