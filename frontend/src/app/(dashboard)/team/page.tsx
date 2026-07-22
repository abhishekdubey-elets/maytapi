'use client';

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { UserPlus } from 'lucide-react';
import { toast } from 'sonner';
import { api } from '@/lib/api';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Dialog } from '@/components/ui/dialog';
import { Input, Label } from '@/components/ui/input';
import { Badge } from '@/components/ui/badge';
import { Table, THead, TR, TH, TD } from '@/components/ui/table';
import { PageHeader, PageLoader } from '@/components/ui/misc';
import { formatDate } from '@/lib/utils';

const ROLES = ['owner', 'admin', 'developer', 'member', 'viewer'];

export default function TeamPage() {
  const qc = useQueryClient();
  const members = useQuery({ queryKey: ['members'], queryFn: api.members });
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({ email: '', role: 'member' });

  const invite = useMutation({
    mutationFn: () => api.invite(form),
    onSuccess: () => {
      setOpen(false);
      setForm({ email: '', role: 'member' });
      toast.success('Invitation sent');
      qc.invalidateQueries({ queryKey: ['members'] });
    },
    onError: (e: any) => toast.error(e?.message ?? 'Failed'),
  });

  return (
    <div>
      <PageHeader
        title="Team"
        description="Invite teammates and manage roles"
        action={<Button onClick={() => setOpen(true)}><UserPlus className="h-4 w-4" /> Invite</Button>}
      />

      {members.isLoading ? (
        <PageLoader />
      ) : (
        <Card>
          <Table>
            <THead>
              <TR><TH>Name</TH><TH>Email</TH><TH>Role</TH><TH>Status</TH><TH>Joined</TH></TR>
            </THead>
            <tbody>
              {members.data?.map((m) => (
                <TR key={m.user_id}>
                  <TD className="font-medium">{m.full_name}</TD>
                  <TD className="text-muted-foreground">{m.email}</TD>
                  <TD><Badge tone="default">{m.role}</Badge></TD>
                  <TD><Badge tone={m.status === 'active' ? 'success' : 'muted'}>{m.status}</Badge></TD>
                  <TD className="text-muted-foreground">{formatDate(m.joined_at)}</TD>
                </TR>
              ))}
            </tbody>
          </Table>
        </Card>
      )}

      <Dialog open={open} onClose={() => setOpen(false)} title="Invite a teammate">
        <div className="space-y-4">
          <div className="space-y-2">
            <Label htmlFor="email">Email</Label>
            <Input id="email" type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} placeholder="teammate@company.com" autoFocus />
          </div>
          <div className="space-y-2">
            <Label htmlFor="role">Role</Label>
            <select id="role" value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })} className="h-10 w-full rounded-md border border-input bg-background px-3 text-sm">
              {ROLES.filter((r) => r !== 'owner').map((r) => <option key={r} value={r}>{r}</option>)}
            </select>
          </div>
          <Button className="w-full" loading={invite.isPending} onClick={() => invite.mutate()}>Send invitation</Button>
        </div>
      </Dialog>
    </div>
  );
}
