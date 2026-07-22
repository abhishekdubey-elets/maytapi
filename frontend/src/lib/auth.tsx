'use client';

import { useRouter } from 'next/navigation';
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react';
import { api, tokens } from './api';
import type { Membership, UserPublic } from './types';

interface AuthState {
  user: UserPublic | null;
  memberships: Membership[];
  activeOrg: string | null;
  loading: boolean;
  refresh: () => Promise<void>;
  setActiveOrg: (orgId: string) => void;
  logout: () => void;
}

const AuthContext = createContext<AuthState | undefined>(undefined);

export function AuthProvider({ children }: { children: ReactNode }) {
  const router = useRouter();
  const [user, setUser] = useState<UserPublic | null>(null);
  const [memberships, setMemberships] = useState<Membership[]>([]);
  const [activeOrg, setActiveOrgState] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    try {
      const me = await api.me();
      setUser(me.user);
      setMemberships(me.memberships);
      const current = tokens.org || me.memberships[0]?.organization_id || null;
      if (current) {
        tokens.setOrg(current);
        setActiveOrgState(current);
      }
    } catch {
      setUser(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (tokens.access) {
      void refresh();
    } else {
      setLoading(false);
    }
  }, [refresh]);

  const setActiveOrg = useCallback((orgId: string) => {
    tokens.setOrg(orgId);
    setActiveOrgState(orgId);
    window.location.reload();
  }, []);

  const logout = useCallback(() => {
    const rt = tokens.refresh;
    if (rt) void api.logout(rt).catch(() => {});
    tokens.clear();
    setUser(null);
    router.push('/login');
  }, [router]);

  return (
    <AuthContext.Provider
      value={{ user, memberships, activeOrg, loading, refresh, setActiveOrg, logout }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used within AuthProvider');
  return ctx;
}
