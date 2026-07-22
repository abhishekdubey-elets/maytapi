'use client';

import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { ShieldCheck, ShieldAlert } from 'lucide-react';
import { toast } from 'sonner';
import { api } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Dialog } from '@/components/ui/dialog';
import { Input, Label } from '@/components/ui/input';
import { Badge } from '@/components/ui/badge';
import { PageHeader } from '@/components/ui/misc';

export default function SettingsPage() {
  const { user, refresh } = useAuth();
  const qc = useQueryClient();
  const [setup, setSetup] = useState<{ qr_svg: string; secret: string; recovery_codes: string[] } | null>(null);
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);

  async function startMfa() {
    setBusy(true);
    try {
      setSetup(await api.mfaSetup());
    } catch (e: any) {
      toast.error(e?.message ?? 'Failed');
    } finally {
      setBusy(false);
    }
  }

  async function enableMfa() {
    setBusy(true);
    try {
      await api.mfaEnable(code);
      toast.success('Two-factor authentication enabled');
      setSetup(null);
      setCode('');
      await refresh();
    } catch (e: any) {
      toast.error(e?.message ?? 'Invalid code');
    } finally {
      setBusy(false);
    }
  }

  async function disableMfa() {
    try {
      await api.mfaDisable();
      toast.success('Two-factor authentication disabled');
      await refresh();
    } catch (e: any) {
      toast.error(e?.message ?? 'Failed');
    }
  }

  return (
    <div className="max-w-2xl">
      <PageHeader title="Settings" description="Manage your profile and security" />

      <Card className="mb-6">
        <CardHeader><CardTitle>Profile</CardTitle></CardHeader>
        <CardContent className="space-y-4">
          <div className="space-y-2">
            <Label>Full name</Label>
            <Input defaultValue={user?.full_name} disabled />
          </div>
          <div className="space-y-2">
            <Label>Email</Label>
            <div className="flex items-center gap-2">
              <Input defaultValue={user?.email} disabled />
              {user?.is_email_verified ? <Badge tone="success">verified</Badge> : <Badge tone="warning">unverified</Badge>}
            </div>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            {user?.has_mfa ? <ShieldCheck className="h-5 w-5 text-emerald-500" /> : <ShieldAlert className="h-5 w-5 text-amber-500" />}
            Two-factor authentication
          </CardTitle>
          <CardDescription>Add an extra layer of security using an authenticator app.</CardDescription>
        </CardHeader>
        <CardContent>
          {user?.has_mfa ? (
            <Button variant="destructive" onClick={disableMfa}>Disable 2FA</Button>
          ) : (
            <Button onClick={startMfa} loading={busy}>Enable 2FA</Button>
          )}
        </CardContent>
      </Card>

      <Dialog open={!!setup} onClose={() => setSetup(null)} title="Set up 2FA" description="Scan with your authenticator app, then enter the 6-digit code.">
        {setup && (
          <div className="space-y-4">
            <div className="flex justify-center rounded-lg bg-white p-4 [&_svg]:h-44 [&_svg]:w-44" dangerouslySetInnerHTML={{ __html: setup.qr_svg }} />
            <p className="text-center text-xs text-muted-foreground">
              Or enter this secret: <code className="rounded bg-muted px-1">{setup.secret}</code>
            </p>
            <div className="rounded-md border border-border bg-muted/50 p-3 text-xs">
              <p className="mb-1 font-medium">Recovery codes (save these):</p>
              <div className="grid grid-cols-2 gap-1 font-mono">
                {setup.recovery_codes.map((c) => <span key={c}>{c}</span>)}
              </div>
            </div>
            <div className="space-y-2">
              <Label htmlFor="mfacode">Verification code</Label>
              <Input id="mfacode" value={code} onChange={(e) => setCode(e.target.value)} placeholder="123456" className="text-center tracking-[0.4em]" />
            </div>
            <Button className="w-full" loading={busy} onClick={enableMfa}>Verify & enable</Button>
          </div>
        )}
      </Dialog>
    </div>
  );
}
