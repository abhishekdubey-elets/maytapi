'use client';

import { useRouter } from 'next/navigation';
import { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { api, tokens } from '@/lib/api';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Input, Label } from '@/components/ui/input';
import { safeNext } from '@/lib/redirect';

export default function VerifyMfaPage() {
  const router = useRouter();
  const [code, setCode] = useState('');
  const [loading, setLoading] = useState(false);
  const [mfaToken, setMfaToken] = useState<string | null>(null);

  useEffect(() => {
    const t = sessionStorage.getItem('om_mfa_token');
    if (!t) router.replace('/login');
    else setMfaToken(t);
  }, [router]);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!mfaToken) return;
    setLoading(true);
    try {
      const res = await api.verifyMfa({ mfa_token: mfaToken, code });
      tokens.setPair(res);
      sessionStorage.removeItem('om_mfa_token');
      // Resume wherever login was headed (e.g. an invitation link) before falling back to the dashboard.
      const next = safeNext(sessionStorage.getItem('om_next'));
      sessionStorage.removeItem('om_next');
      router.push(next);
    } catch (err: any) {
      toast.error(err?.message ?? 'Invalid code');
    } finally {
      setLoading(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Two-factor authentication</CardTitle>
        <CardDescription>Enter the 6-digit code from your authenticator app</CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={onSubmit} className="space-y-4">
          <div className="space-y-2">
            <Label htmlFor="code">Authentication code</Label>
            <Input
              id="code"
              inputMode="numeric"
              autoFocus
              required
              value={code}
              onChange={(e) => setCode(e.target.value)}
              placeholder="123456"
              className="text-center text-lg tracking-[0.5em]"
            />
          </div>
          <Button type="submit" className="w-full" loading={loading}>
            Verify
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}
