'use client';

import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { Suspense, useEffect, useRef, useState } from 'react';
import { CheckCircle2, Loader2, ShieldAlert } from 'lucide-react';
import { api, tokens } from '@/lib/api';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';

type State = 'verifying' | 'done' | 'error';

function VerifyEmailInner() {
  const token = useSearchParams().get('token') ?? '';
  const [state, setState] = useState<State>(token ? 'verifying' : 'error');
  const [message, setMessage] = useState(token ? '' : 'This link is missing its verification token.');
  const ran = useRef(false);

  useEffect(() => {
    if (!token || ran.current) return;
    ran.current = true; // React strict mode double-invokes effects; the token is single-use.
    api
      .verifyEmail(token)
      .then(() => setState('done'))
      .catch((err: any) => {
        setState('error');
        setMessage(err?.message ?? 'This link is invalid or has expired.');
      });
  }, [token]);

  const signedIn = typeof window !== 'undefined' && !!tokens.access;

  if (state === 'verifying') {
    return (
      <Card>
        <CardContent className="flex items-center gap-3 p-6">
          <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
          <span className="text-sm text-muted-foreground">Verifying your email…</span>
        </CardContent>
      </Card>
    );
  }

  if (state === 'done') {
    return (
      <Card>
        <CardHeader>
          <div className="mb-2 flex h-10 w-10 items-center justify-center rounded-full bg-emerald-500/10">
            <CheckCircle2 className="h-5 w-5 text-emerald-500" />
          </div>
          <CardTitle>Email verified</CardTitle>
          <CardDescription>Your address is confirmed — your account is fully active.</CardDescription>
        </CardHeader>
        <CardContent>
          <Link href={signedIn ? '/dashboard' : '/login'} className="text-sm font-medium text-primary hover:underline">
            {signedIn ? 'Go to dashboard' : 'Sign in'}
          </Link>
        </CardContent>
      </Card>
    );
  }

  return (
    <Card>
      <CardHeader>
        <div className="mb-2 flex h-10 w-10 items-center justify-center rounded-full bg-destructive/10">
          <ShieldAlert className="h-5 w-5 text-destructive" />
        </div>
        <CardTitle>Could not verify</CardTitle>
        <CardDescription>{message}</CardDescription>
      </CardHeader>
      <CardContent>
        <Link href={signedIn ? '/settings' : '/login'} className="text-sm font-medium text-primary hover:underline">
          {signedIn ? 'Back to settings' : 'Back to sign in'}
        </Link>
      </CardContent>
    </Card>
  );
}

export default function VerifyEmailPage() {
  return (
    <Suspense fallback={<Card><CardContent className="p-6 text-sm text-muted-foreground">Loading…</CardContent></Card>}>
      <VerifyEmailInner />
    </Suspense>
  );
}
