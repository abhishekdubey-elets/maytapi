'use client';

import { useMemo, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Save } from 'lucide-react';
import { toast } from 'sonner';
import { api } from '@/lib/api';
import type { AgentConfig, AgentConfigIn, AgentPlatform, AgentToolInfo, LlmProvider } from '@/lib/agent-types';
import { Button } from '@/components/ui/button';
import { Input, Label } from '@/components/ui/input';
import { RiskBadge, Toggle, parseList, selectCls, textareaCls, useAgentPerms, useMutationError } from './shared';

const PROVIDERS: LlmProvider[] = ['openai', 'anthropic', 'mock'];
const MAX_INSTRUCTIONS = 8000;

interface FormState {
  enabled: boolean;
  name: string;
  instructions: string;
  llm_provider: '' | LlmProvider;
  model: string;
  reply_in_groups: boolean;
  operator: string;
  allowed: string;
  blocked: string;
  auto_knowledge: boolean;
  daily_token_limit: string;
  allTools: boolean;
  tools: string[];
}

function toState(c: Partial<AgentConfig> | null | undefined): FormState {
  return {
    enabled: c?.enabled ?? false,
    name: c?.name ?? 'Assistant',
    instructions: c?.instructions ?? '',
    llm_provider: (PROVIDERS as string[]).includes(c?.llm_provider ?? '') ? (c!.llm_provider as LlmProvider) : '',
    model: c?.model ?? '',
    reply_in_groups: c?.reply_in_groups ?? false,
    operator: (c?.operator_jids ?? []).join('\n'),
    allowed: (c?.allowed_jids ?? []).join('\n'),
    blocked: (c?.blocked_jids ?? []).join('\n'),
    auto_knowledge: c?.auto_knowledge ?? true,
    daily_token_limit: c?.daily_token_limit != null ? String(c.daily_token_limit) : '',
    allTools: c?.enabled_tools == null,
    tools: c?.enabled_tools ?? [],
  };
}

function toPayload(s: FormState): AgentConfigIn {
  const limit = s.daily_token_limit.trim();
  return {
    enabled: s.enabled,
    name: s.name.trim() || 'Assistant',
    instructions: s.instructions,
    llm_provider: s.llm_provider || null,
    model: s.model.trim() || null,
    reply_in_groups: s.reply_in_groups,
    operator_jids: parseList(s.operator),
    allowed_jids: parseList(s.allowed),
    blocked_jids: parseList(s.blocked),
    auto_knowledge: s.auto_knowledge,
    daily_token_limit: limit ? Number(limit) : null,
    enabled_tools: s.allTools ? null : s.tools,
  };
}

export function AgentConfigForm({
  initial,
  tools,
  platform,
  deviceId,
  onSaved,
  submitLabel = 'Save configuration',
}: {
  initial: Partial<AgentConfig> | null | undefined;
  tools: AgentToolInfo[];
  platform?: AgentPlatform;
  /** Omit for the org default; set to save a per-device override. */
  deviceId?: string | null;
  onSaved?: (c: AgentConfig) => void;
  submitLabel?: string;
}) {
  const qc = useQueryClient();
  const { canWrite } = useAgentPerms();
  const onError = useMutationError('write');
  const [s, setS] = useState<FormState>(() => toState(initial));
  const set = <K extends keyof FormState>(k: K, v: FormState[K]) => setS((p) => ({ ...p, [k]: v }));
  const disabled = !canWrite;

  const limitError = useMemo(() => {
    const v = s.daily_token_limit.trim();
    if (!v) return null;
    const n = Number(v);
    if (!Number.isInteger(n) || n < 1000 || n > 100_000_000) return 'Between 1,000 and 100,000,000, or empty for no org limit.';
    return null;
  }, [s.daily_token_limit]);

  const save = useMutation({
    mutationFn: () => api.agent.saveConfig(toPayload(s), deviceId),
    onSuccess: (c) => {
      toast.success(deviceId ? 'Device override saved' : 'Agent configuration saved');
      qc.invalidateQueries({ queryKey: ['agent', 'config'] });
      qc.invalidateQueries({ queryKey: ['agent', 'tools'] });
      onSaved?.(c);
    },
    onError,
  });

  function toggleTool(name: string) {
    set('tools', s.tools.includes(name) ? s.tools.filter((t) => t !== name) : [...s.tools, name]);
  }

  const idp = deviceId ? `cfg-${deviceId}` : 'cfg-default';

  return (
    <form
      className="space-y-6"
      onSubmit={(e) => {
        e.preventDefault();
        if (limitError) return toast.error(limitError);
        save.mutate();
      }}
    >
      <fieldset disabled={disabled} className="space-y-6">
        <div className="rounded-md border border-border p-4">
          <Toggle
            checked={s.enabled}
            onChange={(v) => set('enabled', v)}
            disabled={disabled}
            label="Agent enabled"
            description="When on, the agent answers incoming WhatsApp messages automatically."
          />
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-2">
            <Label htmlFor={`${idp}-name`}>Agent name</Label>
            <Input id={`${idp}-name`} maxLength={80} value={s.name} onChange={(e) => set('name', e.target.value)} placeholder="Assistant" />
          </div>
          <div className="space-y-2">
            <Label htmlFor={`${idp}-limit`}>Daily token limit</Label>
            <Input
              id={`${idp}-limit`}
              type="number"
              min={1000}
              value={s.daily_token_limit}
              onChange={(e) => set('daily_token_limit', e.target.value)}
              placeholder={platform ? `Platform: ${platform.limits.org_daily_token_limit.toLocaleString()}` : 'No limit'}
            />
            {limitError && <p className="text-xs text-destructive">{limitError}</p>}
          </div>
        </div>

        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <Label htmlFor={`${idp}-instr`}>Business instructions</Label>
            <span className="text-xs text-muted-foreground">
              {s.instructions.length.toLocaleString()} / {MAX_INSTRUCTIONS.toLocaleString()}
            </span>
          </div>
          <textarea
            id={`${idp}-instr`}
            rows={8}
            maxLength={MAX_INSTRUCTIONS}
            value={s.instructions}
            onChange={(e) => set('instructions', e.target.value)}
            className={textareaCls}
            placeholder={'You are the assistant for Acme Bakery. Be friendly and concise.\nOpening hours: 8am–6pm Mon–Sat.\nWe deliver within 10 km; orders over $30 ship free.\nNever promise refunds — hand off to a human instead.'}
          />
          <p className="text-xs text-muted-foreground">
            The agent&apos;s persona, tone, policies and product/business info. Customers never see this text directly.
          </p>
        </div>

        <div className="grid gap-4 rounded-md border border-border p-4 sm:grid-cols-2">
          <Toggle
            checked={s.reply_in_groups}
            onChange={(v) => set('reply_in_groups', v)}
            disabled={disabled}
            label="Reply in groups"
            description="Off: the agent only answers 1:1 chats."
          />
          <Toggle
            checked={s.auto_knowledge}
            onChange={(v) => set('auto_knowledge', v)}
            disabled={disabled}
            label="Auto knowledge"
            description="Automatically look up the knowledge base for every message."
          />
        </div>

        <div className="grid gap-4 md:grid-cols-3">
          <NumberList
            id={`${idp}-op`}
            label="Operator numbers"
            hint="Your staff. They can use operator tools and approve actions over WhatsApp."
            value={s.operator}
            onChange={(v) => set('operator', v)}
          />
          <NumberList
            id={`${idp}-allow`}
            label="Allowed numbers"
            hint="If set, the agent only replies to these numbers. Empty = everyone."
            value={s.allowed}
            onChange={(v) => set('allowed', v)}
          />
          <NumberList
            id={`${idp}-block`}
            label="Blocked numbers"
            hint="The agent never replies to these numbers."
            value={s.blocked}
            onChange={(v) => set('blocked', v)}
          />
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-2">
            <Label htmlFor={`${idp}-prov`}>Provider override</Label>
            <select
              id={`${idp}-prov`}
              value={s.llm_provider}
              onChange={(e) => set('llm_provider', e.target.value as FormState['llm_provider'])}
              className={`${selectCls} w-full`}
            >
              <option value="">Platform default{platform ? ` (${platform.llm_provider})` : ''}</option>
              {PROVIDERS.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </div>
          <div className="space-y-2">
            <Label htmlFor={`${idp}-model`}>Model override</Label>
            <Input
              id={`${idp}-model`}
              maxLength={100}
              value={s.model}
              onChange={(e) => set('model', e.target.value)}
              placeholder={platform ? `Platform default (${platform.model})` : 'Platform default'}
            />
          </div>
        </div>

        <div className="space-y-3">
          <Label>Enabled tools</Label>
          <div className="flex flex-wrap gap-4 text-sm">
            <label className="inline-flex items-center gap-2">
              <input type="radio" checked={s.allTools} onChange={() => set('allTools', true)} className="accent-[hsl(var(--primary))]" />
              All default tools
            </label>
            <label className="inline-flex items-center gap-2">
              <input
                type="radio"
                checked={!s.allTools}
                onChange={() => {
                  setS((p) => ({ ...p, allTools: false, tools: p.tools.length ? p.tools : tools.filter((t) => t.enabled).map((t) => t.name) }));
                }}
                className="accent-[hsl(var(--primary))]"
              />
              Choose specific tools
            </label>
          </div>
          {!s.allTools && (
            <div className="grid max-h-64 gap-2 overflow-y-auto rounded-md border border-border p-3 scrollbar-thin sm:grid-cols-2">
              {tools.length === 0 && <p className="text-sm text-muted-foreground">No tools available.</p>}
              {tools.map((t) => (
                <label key={t.name} className="flex items-start gap-2 rounded-md p-1.5 text-sm hover:bg-accent">
                  <input
                    type="checkbox"
                    checked={s.tools.includes(t.name)}
                    onChange={() => toggleTool(t.name)}
                    className="mt-1 accent-[hsl(var(--primary))]"
                  />
                  <span className="min-w-0">
                    <span className="flex flex-wrap items-center gap-1.5">
                      <span className="font-mono text-xs font-medium">{t.name}</span>
                      <RiskBadge risk={t.risk_level} />
                      {t.kind === 'http' && <span className="text-[10px] uppercase text-muted-foreground">http</span>}
                      {!t.available && <span className="text-[10px] uppercase text-muted-foreground">unavailable</span>}
                    </span>
                    <span className="line-clamp-2 text-xs text-muted-foreground">{t.description}</span>
                  </span>
                </label>
              ))}
            </div>
          )}
        </div>
      </fieldset>

      <div className="flex justify-end">
        <Button type="submit" loading={save.isPending} disabled={disabled}>
          <Save className="h-4 w-4" /> {submitLabel}
        </Button>
      </div>
    </form>
  );
}

function NumberList({
  id,
  label,
  hint,
  value,
  onChange,
}: {
  id: string;
  label: string;
  hint: string;
  value: string;
  onChange: (v: string) => void;
}) {
  const count = parseList(value).length;
  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between">
        <Label htmlFor={id}>{label}</Label>
        <span className="text-xs text-muted-foreground">{count}</span>
      </div>
      <textarea
        id={id}
        rows={4}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className={`${textareaCls} font-mono text-xs`}
        placeholder={'919876543210\n14155550123'}
      />
      <p className="text-xs text-muted-foreground">{hint} Comma or newline separated, international format.</p>
    </div>
  );
}
