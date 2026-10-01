'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { LayoutGrid, MessagesSquare, Activity, BookOpen, Wrench, ShieldCheck } from 'lucide-react';
import { api } from '@/lib/api';
import { cn } from '@/lib/utils';
import { AgentPermsProvider } from '@/components/agent/shared';

const TABS = [
  { href: '/agent', label: 'Overview', icon: LayoutGrid },
  { href: '/agent/conversations', label: 'Conversations', icon: MessagesSquare },
  { href: '/agent/runs', label: 'Runs', icon: Activity },
  { href: '/agent/knowledge', label: 'Knowledge', icon: BookOpen },
  { href: '/agent/tools', label: 'Tools', icon: Wrench },
  { href: '/agent/approvals', label: 'Approvals', icon: ShieldCheck },
];

function AgentNav() {
  const pathname = usePathname();
  // Badge for pending approvals; failures (e.g. 403) simply hide it.
  const pending = useQuery({
    queryKey: ['agent', 'approvals', 'pending-count'],
    queryFn: () => api.agent.approvals({ status: 'pending', limit: 50 }),
    refetchInterval: 30_000,
    retry: false,
  });
  const pendingCount = pending.data?.data.length ?? 0;

  return (
    <nav className="mb-6 flex gap-1 overflow-x-auto rounded-lg bg-muted p-1 scrollbar-thin">
      {TABS.map(({ href, label, icon: Icon }) => {
        const active = href === '/agent' ? pathname === '/agent' : pathname.startsWith(href);
        return (
          <Link
            key={href}
            href={href}
            className={cn(
              'flex shrink-0 items-center gap-2 rounded-md px-4 py-1.5 text-sm font-medium transition-colors',
              active ? 'bg-card shadow-sm' : 'text-muted-foreground hover:text-foreground',
            )}
          >
            <Icon className="h-4 w-4" />
            {label}
            {href === '/agent/approvals' && pendingCount > 0 && (
              <span className="rounded-full bg-amber-500/15 px-1.5 text-[11px] font-semibold text-amber-500">
                {pending.data?.has_more ? `${pendingCount}+` : pendingCount}
              </span>
            )}
          </Link>
        );
      })}
    </nav>
  );
}

export default function AgentLayout({ children }: { children: React.ReactNode }) {
  return (
    <AgentPermsProvider>
      <AgentNav />
      {children}
    </AgentPermsProvider>
  );
}
