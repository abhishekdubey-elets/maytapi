'use client';

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Building2, Users, Smartphone, Send, ShieldAlert, LogOut, Ban, Check } from 'lucide-react';
import { toast } from 'sonner';
import { api } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Badge, StatusBadge } from '@/components/ui/badge';
import { Table, THead, TR, TH, TD } from '@/components/ui/table';
import { EmptyState, PageHeader, PageLoader } from '@/components/ui/misc';
import { StatCard } from '@/components/dashboard/stat-card';
import { cn, formatDate, formatNumber, relativeTime } from '@/lib/utils';

const TABS = ['Organizations', 'Users', 'Devices'] as const;
type Tab = (typeof TABS)[number];

export default function AdminPage() {
  const { user } = useAuth();
  const qc = useQueryClient();
  const [tab, setTab] = useState<Tab>('Organizations');

  const stats = useQuery({ queryKey: ['adminAnalytics'], queryFn: api.adminAnalytics, enabled: !!user?.is_superadmin });
  const health = useQuery({ queryKey: ['adminHealth'], queryFn: api.adminHealth, enabled: !!user?.is_superadmin, refetchInterval: 15000 });
  const orgs = useQuery({ queryKey: ['adminOrgs'], queryFn: api.adminOrgs, enabled: !!user?.is_superadmin && tab === 'Organizations' });
  const users = useQuery({ queryKey: ['adminUsers'], queryFn: api.adminUsers, enabled: !!user?.is_superadmin && tab === 'Users' });
  const devices = useQuery({ queryKey: ['adminDevices'], queryFn: api.adminDevices, enabled: !!user?.is_superadmin && tab === 'Devices' });

  if (!user?.is_superadmin) {
    return (
      <EmptyState
        icon={<ShieldAlert className="h-8 w-8" />}
        title="Superadmin only"
        description="This panel is restricted to platform superadministrators."
      />
    );
  }

  async function act(fn: () => Promise<unknown>, ok: string, keys: string[]) {
    try {
      await fn();
      toast.success(ok);
      keys.forEach((k) => qc.invalidateQueries({ queryKey: [k] }));
    } catch (e: any) {
      toast.error(e?.message ?? 'Action failed');
    }
  }

  return (
    <div>
      <PageHeader title="Admin" description="Platform-wide administration across all organizations" />

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard label="Organizations" value={formatNumber(stats.data?.organizations ?? 0)} icon={Building2} />
        <StatCard label="Users" value={formatNumber(stats.data?.users ?? 0)} icon={Users} tone="emerald" />
        <StatCard
          label="Devices connected"
          value={`${stats.data?.connected_devices ?? 0} / ${stats.data?.devices ?? 0}`}
          icon={Smartphone}
          tone="amber"
        />
        <StatCard label="Messages sent today" value={formatNumber(stats.data?.messages_sent_today ?? 0)} icon={Send} tone="rose" />
      </div>

      {health.data && (
        <Card className="mt-4 flex flex-wrap items-center gap-3 p-4">
          <span className="text-sm font-medium">Platform health:</span>
          <Badge tone={health.data.status === 'ok' ? 'success' : 'warning'}>{health.data.status}</Badge>
          {Object.entries(health.data.checks).map(([k, v]) => (
            <Badge key={k} tone={v === 'ok' ? 'success' : 'destructive'}>{k}: {v}</Badge>
          ))}
        </Card>
      )}

      <div className="mt-6 mb-4 flex gap-1 rounded-lg bg-muted p-1">
        {TABS.map((t) => (
          <button
            key={t}
            onClick={() => setTab(t)}
            className={cn(
              'rounded-md px-4 py-1.5 text-sm font-medium transition-colors',
              tab === t ? 'bg-card shadow-sm' : 'text-muted-foreground hover:text-foreground',
            )}
          >
            {t}
          </button>
        ))}
      </div>

      <Card>
        {tab === 'Organizations' &&
          (orgs.isLoading ? <PageLoader /> : (
            <Table>
              <THead><TR><TH>Name</TH><TH>Slug</TH><TH>Status</TH><TH>Created</TH></TR></THead>
              <tbody>
                {orgs.data?.map((o) => (
                  <TR key={o.id}>
                    <TD className="font-medium">{o.name}</TD>
                    <TD className="font-mono text-xs text-muted-foreground">{o.slug}</TD>
                    <TD><StatusBadge status={o.status} /></TD>
                    <TD className="text-muted-foreground">{formatDate(o.created_at)}</TD>
                  </TR>
                ))}
              </tbody>
            </Table>
          ))}

        {tab === 'Users' &&
          (users.isLoading ? <PageLoader /> : (
            <Table>
              <THead><TR><TH>Email</TH><TH>Status</TH><TH>Role</TH><TH>Created</TH><TH></TH></TR></THead>
              <tbody>
                {users.data?.map((u) => (
                  <TR key={u.id}>
                    <TD className="font-medium">{u.email}</TD>
                    <TD><StatusBadge status={u.status} /></TD>
                    <TD>{u.is_superadmin ? <Badge tone="default">superadmin</Badge> : <span className="text-muted-foreground">user</span>}</TD>
                    <TD className="text-muted-foreground">{formatDate(u.created_at)}</TD>
                    <TD>
                      {u.status === 'active' ? (
                        <Button size="sm" variant="ghost" onClick={() => act(() => api.adminDisableUser(u.id), 'User disabled', ['adminUsers'])}>
                          <Ban className="h-4 w-4 text-destructive" /> Disable
                        </Button>
                      ) : (
                        <Button size="sm" variant="ghost" onClick={() => act(() => api.adminEnableUser(u.id), 'User enabled', ['adminUsers'])}>
                          <Check className="h-4 w-4 text-emerald-500" /> Enable
                        </Button>
                      )}
                    </TD>
                  </TR>
                ))}
              </tbody>
            </Table>
          ))}

        {tab === 'Devices' &&
          (devices.isLoading ? <PageLoader /> : (
            <Table>
              <THead><TR><TH>Name</TH><TH>Status</TH><TH>Phone</TH><TH>Last seen</TH><TH></TH></TR></THead>
              <tbody>
                {devices.data?.map((d) => (
                  <TR key={d.id}>
                    <TD className="font-medium">{d.name}</TD>
                    <TD><StatusBadge status={d.status} /></TD>
                    <TD className="font-mono text-xs text-muted-foreground">{d.phone ? `+${d.phone}` : '—'}</TD>
                    <TD className="text-muted-foreground">{relativeTime(d.last_seen_at)}</TD>
                    <TD>
                      {d.status === 'connected' && (
                        <Button size="sm" variant="ghost" onClick={() => act(() => api.adminForceLogout(d.id), 'Device logged out', ['adminDevices'])}>
                          <LogOut className="h-4 w-4 text-destructive" /> Force logout
                        </Button>
                      )}
                    </TD>
                  </TR>
                ))}
              </tbody>
            </Table>
          ))}
      </Card>
    </div>
  );
}
