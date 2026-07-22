'use client';

import { useQuery } from '@tanstack/react-query';
import { Smartphone, Send, Inbox, Webhook } from 'lucide-react';
import { api } from '@/lib/api';
import { StatCard } from '@/components/dashboard/stat-card';
import { MessagesAreaChart } from '@/components/dashboard/area-chart';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { PageHeader, PageLoader } from '@/components/ui/misc';
import { formatNumber } from '@/lib/utils';

export default function DashboardPage() {
  const overview = useQuery({ queryKey: ['overview'], queryFn: api.overview });
  const series = useQuery({ queryKey: ['ts', 'messages_sent'], queryFn: () => api.timeseries('messages_sent', 30) });

  if (overview.isLoading) return <PageLoader />;
  const o = overview.data;

  return (
    <div>
      <PageHeader title="Dashboard" description="An overview of your WhatsApp activity" />

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard label="Messages sent today" value={formatNumber(o?.messages_sent_today ?? 0)} icon={Send} tone="primary" />
        <StatCard label="Received today" value={formatNumber(o?.messages_received_today ?? 0)} icon={Inbox} tone="emerald" />
        <StatCard label="Active devices" value={`${o?.active_devices ?? 0} / ${o?.total_devices ?? 0}`} icon={Smartphone} tone="amber" />
        <StatCard label="Webhook deliveries" value={formatNumber(o?.webhook_deliveries_today ?? 0)} icon={Webhook} tone="rose" />
      </div>

      <Card className="mt-6">
        <CardHeader>
          <CardTitle>Messages sent — last 30 days</CardTitle>
        </CardHeader>
        <CardContent>
          {series.data ? <MessagesAreaChart points={series.data.points} /> : <PageLoader />}
        </CardContent>
      </Card>
    </div>
  );
}
