'use client';

import { LogOut, ChevronDown } from 'lucide-react';
import { useState } from 'react';
import { useAuth } from '@/lib/auth';
import { Button } from '../ui/button';
import { ThemeToggle } from '../theme-toggle';

export function Topbar() {
  const { user, memberships, activeOrg, setActiveOrg, logout } = useAuth();
  const [open, setOpen] = useState(false);
  const current = memberships.find((m) => m.organization_id === activeOrg) ?? memberships[0];

  return (
    <header className="flex h-16 items-center justify-between border-b border-border bg-card/40 px-4 md:px-6">
      <div className="relative">
        <button
          onClick={() => setOpen((v) => !v)}
          className="flex items-center gap-2 rounded-md px-3 py-1.5 text-sm font-medium hover:bg-accent"
        >
          <span className="flex h-6 w-6 items-center justify-center rounded bg-primary/15 text-xs font-semibold text-primary">
            {current?.organization_name?.[0]?.toUpperCase() ?? 'O'}
          </span>
          {current?.organization_name ?? 'Organization'}
          <ChevronDown className="h-4 w-4 text-muted-foreground" />
        </button>
        {open && (
          <div className="absolute left-0 top-11 z-20 w-56 rounded-md border border-border bg-card p-1 shadow-lg">
            {memberships.map((m) => (
              <button
                key={m.organization_id}
                onClick={() => {
                  setOpen(false);
                  if (m.organization_id !== activeOrg) setActiveOrg(m.organization_id);
                }}
                className="flex w-full items-center justify-between rounded px-3 py-2 text-left text-sm hover:bg-accent"
              >
                <span>{m.organization_name}</span>
                <span className="text-xs text-muted-foreground">{m.role}</span>
              </button>
            ))}
          </div>
        )}
      </div>

      <div className="flex items-center gap-2">
        <ThemeToggle />
        <div className="hidden text-right sm:block">
          <p className="text-sm font-medium leading-tight">{user?.full_name}</p>
          <p className="text-xs text-muted-foreground">{user?.email}</p>
        </div>
        <Button variant="ghost" size="icon" aria-label="Log out" onClick={logout}>
          <LogOut className="h-5 w-5" />
        </Button>
      </div>
    </header>
  );
}
