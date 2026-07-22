'use client';

import { useQuery } from '@tanstack/react-query';
import { Check } from 'lucide-react';
import { toast } from 'sonner';
import { api } from '@/lib/api';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { PageHeader, PageLoader } from '@/components/ui/misc';
import { formatNumber } from '@/lib/utils';

export default function BillingPage() {
  const plans = useQuery({ queryKey: ['plans'], queryFn: api.plans });
  const sub = useQuery({ queryKey: ['subscription'], queryFn: api.subscription, retry: false });

  async function upgrade(code: string) {
    try {
      const { checkout_url } = await api.checkout(code);
      window.location.href = checkout_url;
    } catch (e: any) {
      toast.error(e?.message ?? 'Billing is not configured on this instance');
    }
  }

  if (plans.isLoading) return <PageLoader />;
  const currentCode = sub.data?.plan.code;

  return (
    <div>
      <PageHeader title="Billing" description="Manage your subscription and plan" />

      {sub.data && (
        <Card className="mb-6 max-w-2xl">
          <CardHeader className="flex-row items-center justify-between">
            <CardTitle>Current plan: {sub.data.plan.name}</CardTitle>
            <Badge tone={sub.data.status === 'active' ? 'success' : 'warning'}>{sub.data.status}</Badge>
          </CardHeader>
          <CardContent className="text-sm text-muted-foreground">
            {sub.data.current_period_end && <p>Renews {new Date(sub.data.current_period_end).toLocaleDateString()}</p>}
          </CardContent>
        </Card>
      )}

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-4">
        {plans.data?.map((p) => {
          const current = p.code === currentCode;
          return (
            <Card key={p.id} className={current ? 'border-primary ring-1 ring-primary' : ''}>
              <CardHeader>
                <CardTitle className="flex items-center justify-between">
                  {p.name}
                  {current && <Badge tone="default">Current</Badge>}
                </CardTitle>
                <p className="mt-2 text-3xl font-bold">
                  ${(p.price_cents_month / 100).toFixed(0)}
                  <span className="text-sm font-normal text-muted-foreground">/mo</span>
                </p>
              </CardHeader>
              <CardContent className="space-y-2 text-sm">
                <Feature>{formatNumber(p.included_messages)} messages/mo</Feature>
                <Feature>{p.max_devices} device{p.max_devices > 1 ? 's' : ''}</Feature>
                <Feature>{p.max_team} team members</Feature>
                <Feature>{p.webhook_endpoints} webhook endpoints</Feature>
                <Feature>{formatNumber(p.rate_limit_per_min)} req/min</Feature>
                <Button
                  className="mt-4 w-full"
                  variant={current ? 'outline' : 'default'}
                  disabled={current || p.price_cents_month === 0}
                  onClick={() => upgrade(p.code)}
                >
                  {current ? 'Current plan' : p.price_cents_month === 0 ? 'Free' : 'Upgrade'}
                </Button>
              </CardContent>
            </Card>
          );
        })}
      </div>
    </div>
  );
}

function Feature({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex items-center gap-2">
      <Check className="h-4 w-4 text-primary" />
      <span>{children}</span>
    </div>
  );
}
