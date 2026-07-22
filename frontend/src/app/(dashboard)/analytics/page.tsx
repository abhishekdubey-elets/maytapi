'use client';

import { useQuery } from '@tanstack/react-query';
import { Send, Inbox, Webhook, AlertTriangle } from 'lucide-react';
import { api } from '@/lib/api';
import { StatCard } from '@/components/dashboard/stat-card';
import { MessagesAreaChart } from '@/components/dashboard/area-chart';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { PageHeader, PageLoader } from '@/components/ui/misc';
import { formatNumber } from '@/lib/utils';

export default function AnalyticsPage() {
  const overview = useQuery({ queryKey: ['overview'], queryFn: api.overview });
  const sent = useQuery({ queryKey: ['ts', 'messages_sent'], queryFn: () => api.timeseries('messages_sent', 30) });
  const received = useQuery({ queryKey: ['ts', 'messages_received'], queryFn: () => api.timeseries('messages_received', 30) });

  if (overview.isLoading) return <PageLoader />;
  const o = overview.data;

  return (
    <div>
      <PageHeader title="Analytics" description="Message throughput and delivery health" />
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard label="Sent (30d)" value={formatNumber(o?.messages_sent_month ?? 0)} icon={Send} />
        <StatCard label="Received today" value={formatNumber(o?.messages_received_today ?? 0)} icon={Inbox} tone="emerald" />
        <StatCard label="Webhook deliveries" value={formatNumber(o?.webhook_deliveries_today ?? 0)} icon={Webhook} tone="amber" />
        <StatCard label="Error rate" value={`${((o?.error_rate ?? 0) * 100).toFixed(1)}%`} icon={AlertTriangle} tone="rose" />
      </div>
      <div className="mt-6 grid grid-cols-1 gap-6 xl:grid-cols-2">
        <Card>
          <CardHeader><CardTitle>Messages sent</CardTitle></CardHeader>
          <CardContent>{sent.data ? <MessagesAreaChart points={sent.data.points} /> : <PageLoader />}</CardContent>
        </Card>
        <Card>
          <CardHeader><CardTitle>Messages received</CardTitle></CardHeader>
          <CardContent>{received.data ? <MessagesAreaChart points={received.data.points} /> : <PageLoader />}</CardContent>
        </Card>
      </div>
    </div>
  );
}
