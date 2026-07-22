'use client';

import { useQuery } from '@tanstack/react-query';
import { api } from '@/lib/api';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { PageHeader, PageLoader } from '@/components/ui/misc';
import { formatBytes, formatNumber } from '@/lib/utils';

function Meter({ label, used, limit, format = formatNumber }: { label: string; used: number; limit: number; format?: (n: number) => string }) {
  const pct = limit > 0 ? Math.min(100, (used / limit) * 100) : 0;
  const tone = pct > 90 ? 'bg-rose-500' : pct > 70 ? 'bg-amber-500' : 'bg-primary';
  return (
    <div>
      <div className="mb-1.5 flex items-center justify-between text-sm">
        <span className="font-medium">{label}</span>
        <span className="text-muted-foreground">{format(used)} / {format(limit)}</span>
      </div>
      <div className="h-2 w-full overflow-hidden rounded-full bg-muted">
        <div className={`h-full rounded-full ${tone}`} style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}

export default function UsagePage() {
  const usage = useQuery({ queryKey: ['usage'], queryFn: api.usage });
  if (usage.isLoading) return <PageLoader />;
  const u = usage.data!;

  return (
    <div>
      <PageHeader title="Usage" description="Current billing period consumption vs plan limits" />
      <Card className="max-w-2xl">
        <CardHeader className="flex-row items-center justify-between">
          <CardTitle>Current period</CardTitle>
          <Badge tone="default">{u.plan}</Badge>
        </CardHeader>
        <CardContent className="space-y-6">
          <Meter label="Messages" used={u.messages_used} limit={u.messages_included} />
          <Meter label="Devices" used={u.devices_used} limit={u.devices_limit} />
          <Meter label="Team members" used={u.team_used} limit={u.team_limit} />
          <Meter label="Storage" used={u.storage_bytes} limit={u.storage_limit} format={formatBytes} />
        </CardContent>
      </Card>
    </div>
  );
}
