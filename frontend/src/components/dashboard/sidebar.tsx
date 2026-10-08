'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import {
  LayoutDashboard,
  Smartphone,
  MessageSquare,
  Send,
  Image as ImageIcon,
  Webhook,
  KeyRound,
  BarChart3,
  Gauge,
  ScrollText,
  CreditCard,
  Users,
  Settings,
  ShieldAlert,
  MessageCircle,
  Bot,
  BriefcaseBusiness,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { useAuth } from '@/lib/auth';

const NAV = [
  { href: '/dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { href: '/devices', label: 'Devices', icon: Smartphone },
  { href: '/messages', label: 'Messages', icon: MessageSquare },
  { href: '/bulk', label: 'Bulk', icon: Send },
  { href: '/agent', label: 'AI Agent', icon: Bot },
  { href: '/employee', label: 'AI Employee', icon: BriefcaseBusiness },
  { href: '/media', label: 'Media', icon: ImageIcon },
  { href: '/webhooks', label: 'Webhooks', icon: Webhook },
  { href: '/api-keys', label: 'API Keys', icon: KeyRound },
  { href: '/analytics', label: 'Analytics', icon: BarChart3 },
  { href: '/usage', label: 'Usage', icon: Gauge },
  { href: '/logs', label: 'Audit Logs', icon: ScrollText },
  { href: '/billing', label: 'Billing', icon: CreditCard },
  { href: '/team', label: 'Team', icon: Users },
  { href: '/settings', label: 'Settings', icon: Settings },
];

export function Sidebar() {
  const pathname = usePathname();
  const { user } = useAuth();
  const items = user?.is_superadmin
    ? [...NAV, { href: '/admin', label: 'Admin', icon: ShieldAlert }]
    : NAV;

  return (
    <aside className="hidden w-60 shrink-0 flex-col border-r border-border bg-card/40 md:flex">
      <div className="flex h-16 items-center gap-2 border-b border-border px-6">
        <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary text-primary-foreground">
          <MessageCircle className="h-5 w-5" />
        </div>
        <span className="text-lg font-semibold tracking-tight">OpenMaytapi</span>
      </div>
      <nav className="flex-1 space-y-1 overflow-y-auto p-3 scrollbar-thin">
        {items.map(({ href, label, icon: Icon }) => {
          const active = pathname === href || (href !== '/dashboard' && pathname.startsWith(href));
          return (
            <Link
              key={href}
              href={href}
              className={cn(
                'flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium transition-colors',
                active
                  ? 'bg-primary/10 text-primary'
                  : 'text-muted-foreground hover:bg-accent hover:text-foreground',
              )}
            >
              <Icon className="h-[18px] w-[18px]" />
              {label}
            </Link>
          );
        })}
      </nav>
      <div className="border-t border-border p-4 text-xs text-muted-foreground">
        <p>OpenMaytapi v0.1</p>
      </div>
    </aside>
  );
}
