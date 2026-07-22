'use client';

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useMemo, useRef, useState } from 'react';
import { Send, MessageSquare, Plus, Users, User, ArrowLeft, Check, CheckCheck } from 'lucide-react';
import { toast } from 'sonner';
import { api } from '@/lib/api';
import { Button } from '@/components/ui/button';
import { Input, Label } from '@/components/ui/input';
import { Dialog } from '@/components/ui/dialog';
import { EmptyState, PageLoader, Spinner } from '@/components/ui/misc';
import { cn, formatDate, relativeTime } from '@/lib/utils';
import type { Message } from '@/lib/types';

const isGroup = (jid: string | null | undefined) => !!jid?.endsWith('@g.us');

function chatLabel(jid: string | null | undefined): string {
  if (!jid) return 'Unknown';
  const id = jid.split('@')[0];
  if (isGroup(jid)) return `Group · ${id.slice(-6)}`;
  if (jid.endsWith('@lid')) return `${id} (hidden #)`;
  return id;
}

interface Target {
  jid: string | null; // thread key (null until first send resolves it)
  to: string; // what we actually send to
  label: string;
}

export default function MessagesPage() {
  const qc = useQueryClient();
  const devices = useQuery({ queryKey: ['devices'], queryFn: api.devices });
  const connected = useMemo(() => devices.data?.filter((d) => d.status === 'connected') ?? [], [devices.data]);
  const [deviceId, setDeviceId] = useState('');
  const activeDevice = deviceId || connected[0]?.id || devices.data?.[0]?.id || '';

  const [target, setTarget] = useState<Target | null>(null);
  const [text, setText] = useState('');
  const [newChatOpen, setNewChatOpen] = useState(false);

  const conversations = useQuery({
    queryKey: ['conversations', activeDevice],
    queryFn: () => api.conversations(activeDevice || undefined),
    enabled: !!devices.data,
    refetchInterval: 5000,
  });

  const thread = useQuery({
    queryKey: ['thread', target?.jid, activeDevice],
    queryFn: () => api.messages({ chat_jid: target!.jid!, device_id: activeDevice || undefined, limit: '100' }),
    enabled: !!target?.jid,
    refetchInterval: 3000,
  });

  const send = useMutation({
    mutationFn: () => api.sendMessage({ device_id: activeDevice, to: target!.to, text: text.trim() }),
    onSuccess: (res) => {
      setText('');
      // A brand-new chat has no jid yet — adopt the resolved JID so the thread loads.
      if (target && !target.jid) setTarget({ ...target, jid: res.to, to: res.to });
      qc.invalidateQueries({ queryKey: ['thread'] });
      qc.invalidateQueries({ queryKey: ['conversations'] });
    },
    onError: (e: any) => toast.error(e?.message ?? 'Failed to send'),
  });

  const bottomRef = useRef<HTMLDivElement>(null);
  const msgs = useMemo(() => (thread.data ? [...thread.data.data].reverse() : []), [thread.data]);
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [msgs.length, target?.jid]);

  if (devices.isLoading) return <PageLoader />;
  if (!connected.length) {
    return (
      <EmptyState
        icon={<MessageSquare className="h-8 w-8" />}
        title="No connected device"
        description="Connect a WhatsApp device first, then come back to chat."
      />
    );
  }

  return (
    <div className="flex h-[calc(100vh-8rem)] overflow-hidden rounded-lg border border-border bg-card">
      {/* ── Conversation list ── */}
      <div className={cn('w-full shrink-0 flex-col border-r border-border md:flex md:w-80', target && 'hidden md:flex')}>
        <div className="flex items-center gap-2 border-b border-border p-3">
          {connected.length > 1 && (
            <select
              value={activeDevice}
              onChange={(e) => setDeviceId(e.target.value)}
              className="h-9 flex-1 rounded-md border border-input bg-background px-2 text-sm"
            >
              {connected.map((d) => (
                <option key={d.id} value={d.id}>{d.name}</option>
              ))}
            </select>
          )}
          <Button size="sm" className="ml-auto" onClick={() => setNewChatOpen(true)}>
            <Plus className="h-4 w-4" /> New
          </Button>
        </div>
        <div className="flex-1 overflow-y-auto scrollbar-thin">
          {conversations.isLoading ? (
            <div className="p-8 text-center"><Spinner /></div>
          ) : !conversations.data?.length ? (
            <p className="p-8 text-center text-sm text-muted-foreground">
              No conversations yet. Hit <b>New</b> to start one.
            </p>
          ) : (
            conversations.data.map((c) => (
              <button
                key={c.chat_jid}
                onClick={() => setTarget({ jid: c.chat_jid, to: c.chat_jid!, label: chatLabel(c.chat_jid) })}
                className={cn(
                  'flex w-full items-center gap-3 border-b border-border/50 p-3 text-left transition-colors hover:bg-accent',
                  target?.jid === c.chat_jid && 'bg-accent',
                )}
              >
                <div className={cn('flex h-10 w-10 shrink-0 items-center justify-center rounded-full', isGroup(c.chat_jid) ? 'bg-amber-500/15 text-amber-500' : 'bg-primary/15 text-primary')}>
                  {isGroup(c.chat_jid) ? <Users className="h-5 w-5" /> : <User className="h-5 w-5" />}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-2">
                    <p className="truncate text-sm font-medium">{chatLabel(c.chat_jid)}</p>
                    <span className="shrink-0 text-[11px] text-muted-foreground">{relativeTime(c.created_at)}</span>
                  </div>
                  <p className="truncate text-xs text-muted-foreground">
                    {c.direction === 'outbound' ? 'You: ' : ''}
                    {c.payload?.text ?? c.payload?.caption ?? `[${c.type}]`}
                  </p>
                </div>
              </button>
            ))
          )}
        </div>
      </div>

      {/* ── Thread ── */}
      <div className={cn('flex flex-1 flex-col', !target && 'hidden md:flex')}>
        {!target ? (
          <div className="flex flex-1 items-center justify-center text-sm text-muted-foreground">
            Select a conversation or start a new one.
          </div>
        ) : (
          <>
            <div className="flex items-center gap-3 border-b border-border p-3">
              <Button variant="ghost" size="icon" className="md:hidden" onClick={() => setTarget(null)}>
                <ArrowLeft className="h-5 w-5" />
              </Button>
              <div className={cn('flex h-9 w-9 items-center justify-center rounded-full', isGroup(target.jid) ? 'bg-amber-500/15 text-amber-500' : 'bg-primary/15 text-primary')}>
                {isGroup(target.jid) ? <Users className="h-4 w-4" /> : <User className="h-4 w-4" />}
              </div>
              <div>
                <p className="text-sm font-medium">{target.label}</p>
                <p className="text-[11px] text-muted-foreground">{isGroup(target.jid) ? 'Group' : target.to.split('@')[0]}</p>
              </div>
            </div>

            <div className="flex-1 space-y-2 overflow-y-auto scrollbar-thin bg-muted/20 p-4">
              {thread.isLoading && !msgs.length ? (
                <div className="pt-8 text-center"><Spinner /></div>
              ) : !msgs.length ? (
                <p className="pt-8 text-center text-sm text-muted-foreground">No messages yet — say hello 👋</p>
              ) : (
                msgs.map((m) => <Bubble key={m.id} m={m} />)
              )}
              <div ref={bottomRef} />
            </div>

            <form
              onSubmit={(e) => { e.preventDefault(); if (text.trim()) send.mutate(); }}
              className="flex items-center gap-2 border-t border-border p-3"
            >
              <Input
                value={text}
                onChange={(e) => setText(e.target.value)}
                placeholder="Type a message…"
                autoFocus
              />
              <Button type="submit" size="icon" loading={send.isPending} disabled={!text.trim()}>
                <Send className="h-4 w-4" />
              </Button>
            </form>
          </>
        )}
      </div>

      <NewChatDialog
        open={newChatOpen}
        onClose={() => setNewChatOpen(false)}
        deviceId={activeDevice}
        onPick={(t) => { setTarget(t); setNewChatOpen(false); }}
      />
    </div>
  );
}

function Bubble({ m }: { m: Message }) {
  const out = m.direction === 'outbound';
  return (
    <div className={cn('flex', out ? 'justify-end' : 'justify-start')}>
      <div
        className={cn(
          'max-w-[75%] rounded-2xl px-3 py-2 text-sm shadow-sm',
          out ? 'rounded-br-sm bg-primary text-primary-foreground' : 'rounded-bl-sm bg-card border border-border',
        )}
      >
        <p className="whitespace-pre-wrap break-words">{m.payload?.text ?? m.payload?.caption ?? `[${m.type}]`}</p>
        <div className={cn('mt-1 flex items-center justify-end gap-1 text-[10px]', out ? 'text-primary-foreground/70' : 'text-muted-foreground')}>
          {formatDate(m.timestamp ?? m.created_at)}
          {out && (m.status === 'read' ? <CheckCheck className="h-3 w-3" /> : m.status === 'delivered' ? <CheckCheck className="h-3 w-3 opacity-60" /> : <Check className="h-3 w-3 opacity-60" />)}
        </div>
      </div>
    </div>
  );
}

function NewChatDialog({
  open,
  onClose,
  deviceId,
  onPick,
}: {
  open: boolean;
  onClose: () => void;
  deviceId: string;
  onPick: (t: Target) => void;
}) {
  const [tab, setTab] = useState<'number' | 'group'>('number');
  const [number, setNumber] = useState('');
  const groups = useQuery({
    queryKey: ['groups', deviceId],
    queryFn: () => api.groups(deviceId),
    enabled: open && tab === 'group' && !!deviceId,
  });

  return (
    <Dialog open={open} onClose={onClose} title="New message">
      <div className="mb-4 flex gap-1 rounded-lg bg-muted p-1">
        {(['number', 'group'] as const).map((t) => (
          <button
            key={t}
            onClick={() => setTab(t)}
            className={cn('flex-1 rounded-md py-1.5 text-sm font-medium capitalize', tab === t ? 'bg-card shadow-sm' : 'text-muted-foreground')}
          >
            {t === 'number' ? 'Phone number' : 'Group'}
          </button>
        ))}
      </div>

      {tab === 'number' ? (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            const n = number.trim();
            if (n) onPick({ jid: null, to: n, label: n });
          }}
          className="space-y-3"
        >
          <div className="space-y-2">
            <Label htmlFor="num">Phone number (with country code)</Label>
            <Input id="num" value={number} onChange={(e) => setNumber(e.target.value)} placeholder="919667008309" autoFocus />
            <p className="text-xs text-muted-foreground">Full international format, no “+”. E.g. 91 for India, 1 for US.</p>
          </div>
          <Button type="submit" className="w-full" disabled={!number.trim()}>Start chat</Button>
        </form>
      ) : (
        <div className="max-h-72 space-y-1 overflow-y-auto scrollbar-thin">
          {groups.isLoading ? (
            <div className="py-8 text-center"><Spinner /></div>
          ) : groups.isError ? (
            <p className="py-8 text-center text-sm text-muted-foreground">
              {(groups.error as { message?: string })?.message ?? 'Couldn’t load groups.'}
            </p>
          ) : !groups.data?.length ? (
            <p className="py-8 text-center text-sm text-muted-foreground">No groups found for this device.</p>
          ) : (
            groups.data.map((g) => (
              <button
                key={g.id}
                onClick={() => onPick({ jid: g.id, to: g.id, label: g.subject })}
                className="flex w-full items-center gap-3 rounded-md p-2 text-left hover:bg-accent"
              >
                <div className="flex h-9 w-9 items-center justify-center rounded-full bg-amber-500/15 text-amber-500">
                  <Users className="h-4 w-4" />
                </div>
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium">{g.subject}</p>
                  <p className="text-xs text-muted-foreground">{g.size} members</p>
                </div>
              </button>
            ))
          )}
        </div>
      )}
    </Dialog>
  );
}
