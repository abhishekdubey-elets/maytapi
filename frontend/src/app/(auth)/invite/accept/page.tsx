'use client';

import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { Suspense, useState } from 'react';
import { CheckCircle2, LogIn, ShieldAlert, Users } from 'lucide-react';
import { toast } from 'sonner';
import { api, tokens } from '@/lib/api';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';

function AcceptInviteInner() {
  const router = useRouter();
  const token = useSearchParams().get('token') ?? '';
  const [loading, setLoading] = useState(false);
  const [accepted, setAccepted] = useState(false);

  // Accepting is an authenticated call, so an unauthenticated visitor has to sign in first — and must
  // land back here afterwards, or the invitation is lost.
  const returnTo = `/invite/accept?token=${encodeURIComponent(token)}`;
  const signedIn = typeof window !== 'undefined' && !!tokens.access;

  async function accept() {
    setLoading(true);
    try {
      await api.acceptInvitation(token);
      setAccepted(true);
      setTimeout(() => router.push('/dashboard'), 1800);
    } catch (err: any) {
      toast.error(err?.message ?? 'Could not accept this invitation');
    } finally {
      setLoading(false);
    }
  }

  if (!token) {
    return (
      <Card>
        <CardHeader>
          <div className="mb-2 flex h-10 w-10 items-center justify-center rounded-full bg-destructive/10">
            <ShieldAlert className="h-5 w-5 text-destructive" />
          </div>
          <CardTitle>Invitation link is incomplete</CardTitle>
          <CardDescription>
            This page needs the full link from your invitation email. Ask your teammate to resend it.
          </CardDescription>
        </CardHeader>
      </Card>
    );
  }

  if (accepted) {
    return (
      <Card>
        <CardHeader>
          <div className="mb-2 flex h-10 w-10 items-center justify-center rounded-full bg-emerald-500/10">
            <CheckCircle2 className="h-5 w-5 text-emerald-500" />
          </div>
          <CardTitle>You&apos;re in</CardTitle>
          <CardDescription>Invitation accepted — taking you to the dashboard…</CardDescription>
        </CardHeader>
        <CardContent>
          <Link href="/dashboard" className="text-sm font-medium text-primary hover:underline">
            Go to dashboard
          </Link>
        </CardContent>
      </Card>
    );
  }

  if (!signedIn) {
    return (
      <Card>
        <CardHeader>
          <div className="mb-2 flex h-10 w-10 items-center justify-center rounded-full bg-primary/10">
            <LogIn className="h-5 w-5 text-primary" />
          </div>
          <CardTitle>Sign in to accept</CardTitle>
          <CardDescription>
            You&apos;ve been invited to join a team on OpenMaytapi. Sign in — or create an account with the
            email the invite was sent to — and we&apos;ll bring you straight back here.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <Button className="w-full" onClick={() => router.push(`/login?next=${encodeURIComponent(returnTo)}`)}>
            Sign in
          </Button>
          <Button
            variant="outline"
            className="w-full"
            onClick={() => router.push(`/register?next=${encodeURIComponent(returnTo)}`)}
          >
            Create an account
          </Button>
        </CardContent>
      </Card>
    );
  }

  return (
    <Card>
      <CardHeader>
        <div className="mb-2 flex h-10 w-10 items-center justify-center rounded-full bg-primary/10">
          <Users className="h-5 w-5 text-primary" />
        </div>
        <CardTitle>Accept your invitation</CardTitle>
        <CardDescription>
          You&apos;ve been invited to join a team. Accepting adds your account to that organization.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <Button className="w-full" loading={loading} onClick={accept}>
          Accept invitation
        </Button>
        <Link
          href="/dashboard"
          className="block text-center text-sm text-muted-foreground hover:text-foreground"
        >
          Not now
        </Link>
      </CardContent>
    </Card>
  );
}

export default function AcceptInvitePage() {
  return (
    <Suspense fallback={<Card><CardContent className="p-6 text-sm text-muted-foreground">Loading…</CardContent></Card>}>
      <AcceptInviteInner />
    </Suspense>
  );
}
