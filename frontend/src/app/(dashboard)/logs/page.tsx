'use client';

import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { ScrollText, Search } from 'lucide-react';
import { api } from '@/lib/api';
import { Card } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Badge } from '@/components/ui/badge';
import { Table, THead, TR, TH, TD } from '@/components/ui/table';
import { EmptyState, PageHeader, PageLoader } from '@/components/ui/misc';
import { formatDate } from '@/lib/utils';

// Colour-code by the action's resource prefix so the trail is scannable.
function toneFor(action: string) {
  if (action.startsWith('user.') || action.startsWith('admin.')) return 'default' as const;
  if (action.includes('delete') || action.includes('revoke') || action.includes('disable')) return 'destructive' as const;
  if (action.startsWith('device.') || action.startsWith('group.')) return 'success' as const;
  if (action.startsWith('billing.')) return 'warning' as const;
  return 'muted' as const;
}

export default function AuditLogsPage() {
  const [action, setAction] = useState('');
  const logs = useQuery({
    queryKey: ['audit', action],
    queryFn: () => api.auditLogs({ action: action || undefined, limit: 100 }),
    refetchInterval: 15000,
  });

  return (
    <div>
      <PageHeader title="Audit logs" description="Immutable record of every state-changing action in this organization" />

      <div className="mb-4 flex items-center gap-2">
        <div className="relative max-w-xs flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            value={action}
            onChange={(e) => setAction(e.target.value)}
            placeholder="Filter by action, e.g. device."
            className="pl-9"
          />
        </div>
        {logs.data && <span className="text-sm text-muted-foreground">{logs.data.data.length} entries</span>}
      </div>

      {logs.isLoading ? (
        <PageLoader />
      ) : !logs.data?.data.length ? (
        <EmptyState
          icon={<ScrollText className="h-8 w-8" />}
          title="No audit entries"
          description={action ? 'No actions match that filter.' : 'Actions like logins, device changes and key rotations will appear here.'}
        />
      ) : (
        <Card>
          <Table>
            <THead>
              <TR><TH>Action</TH><TH>Target</TH><TH>IP</TH><TH>Details</TH><TH>When</TH></TR>
            </THead>
            <tbody>
              {logs.data.data.map((l) => (
                <TR key={l.id}>
                  <TD><Badge tone={toneFor(l.action)}>{l.action}</Badge></TD>
                  <TD className="text-muted-foreground">
                    {l.target_type ? (
                      <span className="font-mono text-xs">
                        {l.target_type}
                        {l.target_id ? `:${String(l.target_id).slice(0, 8)}` : ''}
                      </span>
                    ) : '—'}
                  </TD>
                  <TD className="font-mono text-xs text-muted-foreground">{l.ip ?? '—'}</TD>
                  <TD className="max-w-[280px] truncate text-xs text-muted-foreground">
                    {Object.keys(l.metadata_ ?? {}).length ? JSON.stringify(l.metadata_) : '—'}
                  </TD>
                  <TD className="whitespace-nowrap text-muted-foreground">{formatDate(l.created_at)}</TD>
                </TR>
              ))}
            </tbody>
          </Table>
        </Card>
      )}
    </div>
  );
}
