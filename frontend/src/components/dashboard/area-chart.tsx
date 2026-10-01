'use client';

import { Area, AreaChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import type { TimeseriesPoint } from '@/lib/types';

export function MessagesAreaChart({
  points,
  granularity = 'day',
  name,
  gradientId = 'fill',
}: {
  points: TimeseriesPoint[];
  /** 'hour' renders time-of-day labels for hourly buckets. */
  granularity?: 'day' | 'hour';
  /** Series name shown in the tooltip. */
  name?: string;
  /** Unique id when several charts render on one page. */
  gradientId?: string;
}) {
  const data = points.map((p) => ({
    day:
      granularity === 'hour'
        ? new Date(p.day).toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit' })
        : new Date(p.day).toLocaleDateString(undefined, { month: 'short', day: 'numeric' }),
    value: p.value,
  }));

  return (
    <ResponsiveContainer width="100%" height={280}>
      <AreaChart data={data} margin={{ top: 10, right: 10, left: -20, bottom: 0 }}>
        <defs>
          <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
            <stop offset="5%" stopColor="hsl(var(--primary))" stopOpacity={0.35} />
            <stop offset="95%" stopColor="hsl(var(--primary))" stopOpacity={0} />
          </linearGradient>
        </defs>
        <XAxis dataKey="day" tick={{ fontSize: 12, fill: 'hsl(var(--muted-foreground))' }} tickLine={false} axisLine={false} minTickGap={24} />
        <YAxis tick={{ fontSize: 12, fill: 'hsl(var(--muted-foreground))' }} tickLine={false} axisLine={false} allowDecimals={false} width={48} />
        <Tooltip
          contentStyle={{
            background: 'hsl(var(--card))',
            border: '1px solid hsl(var(--border))',
            borderRadius: 8,
            fontSize: 12,
          }}
          labelStyle={{ color: 'hsl(var(--muted-foreground))' }}
        />
        <Area type="monotone" dataKey="value" name={name} stroke="hsl(var(--primary))" strokeWidth={2} fill={`url(#${gradientId})`} />
      </AreaChart>
    </ResponsiveContainer>
  );
}
