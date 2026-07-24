'use client';

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Plus, Send, Pause, Play, X, Upload, ListChecks, ChevronDown, Paperclip } from 'lucide-react';
import { toast } from 'sonner';
import { api } from '@/lib/api';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Dialog } from '@/components/ui/dialog';
import { Input, Label } from '@/components/ui/input';
import { StatusBadge } from '@/components/ui/badge';
import { Table, THead, TR, TH, TD } from '@/components/ui/table';
import { EmptyState, PageHeader, PageLoader, Spinner } from '@/components/ui/misc';
import { formatDate, formatNumber } from '@/lib/utils';
import type { CsvValidation } from '@/lib/types';

type MediaKind = 'image' | 'video' | 'audio' | 'document';

/** Map a browser MIME type to the send kind the API expects; null if unsupported. */
function mediaKind(mime: string): MediaKind | null {
  if (mime.startsWith('image/')) return 'image';
  if (mime.startsWith('video/')) return 'video';
  if (mime.startsWith('audio/')) return 'audio';
  // Everything else rides the document path, which is what WhatsApp does for arbitrary files.
  if (mime === 'application/pdf' || mime.startsWith('application/') || mime.startsWith('text/')) return 'document';
  return null;
}

export default function BulkPage() {
  const qc = useQueryClient();
  const jobs = useQuery({ queryKey: ['bulkJobs'], queryFn: api.bulkJobs, refetchInterval: 4000 });
  const [open, setOpen] = useState(false);
  const [expanded, setExpanded] = useState<string | null>(null);

  async function act(fn: () => Promise<unknown>, ok: string) {
    try {
      await fn();
      toast.success(ok);
      qc.invalidateQueries({ queryKey: ['bulkJobs'] });
    } catch (e: any) {
      toast.error(e?.message ?? 'Action failed');
    }
  }

  return (
    <div>
      <PageHeader
        title="Bulk messaging"
        description="Send templated messages to many recipients, rate-limited per device"
        action={<Button onClick={() => setOpen(true)}><Plus className="h-4 w-4" /> New job</Button>}
      />

      {jobs.isLoading ? (
        <PageLoader />
      ) : !jobs.data?.length ? (
        <EmptyState
          icon={<Send className="h-8 w-8" />}
          title="No bulk jobs yet"
          description="Upload a CSV of recipients and a message template to start your first campaign."
          action={<Button onClick={() => setOpen(true)}><Plus className="h-4 w-4" /> New job</Button>}
        />
      ) : (
        <div className="space-y-3">
          {jobs.data.map((j) => (
            <Card key={j.id} className="p-5">
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <p className="truncate font-medium">{j.name}</p>
                    <StatusBadge status={j.status} />
                  </div>
                  <p className="mt-1 text-xs text-muted-foreground">
                    {formatNumber(j.processed)} / {formatNumber(j.total)} processed ·{' '}
                    <span className="text-emerald-500">{formatNumber(j.succeeded)} sent</span>
                    {j.failed > 0 && <> · <span className="text-destructive">{formatNumber(j.failed)} failed</span></>}
                    {' '}· {j.rate_per_min}/min · {formatDate(j.created_at)}
                  </p>
                  <div className="mt-3 h-2 w-full overflow-hidden rounded-full bg-muted">
                    <div
                      className={`h-full rounded-full transition-all ${j.failed > 0 ? 'bg-amber-500' : 'bg-primary'}`}
                      style={{ width: `${Math.min(100, j.progress_pct)}%` }}
                    />
                  </div>
                </div>
                <div className="flex shrink-0 gap-2">
                  {j.status === 'running' || j.status === 'pending' ? (
                    <Button size="sm" variant="outline" onClick={() => act(() => api.bulkPause(j.id), 'Paused')}>
                      <Pause className="h-4 w-4" /> Pause
                    </Button>
                  ) : j.status === 'paused' ? (
                    <Button size="sm" variant="outline" onClick={() => act(() => api.bulkResume(j.id), 'Resumed')}>
                      <Play className="h-4 w-4" /> Resume
                    </Button>
                  ) : null}
                  {!['completed', 'canceled'].includes(j.status) && (
                    <Button size="sm" variant="ghost" onClick={() => act(() => api.bulkCancel(j.id), 'Canceled')}>
                      <X className="h-4 w-4 text-destructive" />
                    </Button>
                  )}
                  <Button size="sm" variant="secondary" onClick={() => setExpanded(expanded === j.id ? null : j.id)}>
                    <ListChecks className="h-4 w-4" />
                    <ChevronDown className={`h-3 w-3 transition-transform ${expanded === j.id ? 'rotate-180' : ''}`} />
                  </Button>
                </div>
              </div>
              {expanded === j.id && <JobItems jobId={j.id} />}
            </Card>
          ))}
        </div>
      )}

      <NewJobDialog open={open} onClose={() => setOpen(false)} onCreated={() => { setOpen(false); qc.invalidateQueries({ queryKey: ['bulkJobs'] }); }} />
    </div>
  );
}

function JobItems({ jobId }: { jobId: string }) {
  const items = useQuery({ queryKey: ['bulkItems', jobId], queryFn: () => api.bulkItems(jobId), refetchInterval: 5000 });
  if (items.isLoading) return <div className="py-6 text-center"><Spinner /></div>;
  if (!items.data?.data.length) return <p className="py-6 text-center text-sm text-muted-foreground">No recipients.</p>;
  return (
    <div className="mt-4 border-t border-border pt-2">
      <Table>
        <THead><TR><TH>Recipient</TH><TH>Status</TH><TH>Attempt</TH><TH>Error</TH><TH>Processed</TH></TR></THead>
        <tbody>
          {items.data.data.map((i) => (
            <TR key={i.id}>
              <TD className="font-mono text-xs">{i.to}</TD>
              <TD><StatusBadge status={i.status} /></TD>
              <TD className="text-muted-foreground">{i.attempt}</TD>
              <TD className="max-w-[220px] truncate text-xs text-destructive">{i.error ?? '—'}</TD>
              <TD className="text-muted-foreground">{formatDate(i.processed_at)}</TD>
            </TR>
          ))}
        </tbody>
      </Table>
    </div>
  );
}

function NewJobDialog({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated: () => void }) {
  const devices = useQuery({ queryKey: ['devices'], queryFn: api.devices, enabled: open });
  const connected = devices.data?.filter((d) => d.status === 'connected') ?? [];
  const [deviceId, setDeviceId] = useState('');
  const [name, setName] = useState('');
  const [template, setTemplate] = useState('');
  // 12/min ≈ one message every 5s — matches the backend default and is the safer pace for an
  // unofficial WhatsApp client. Raising it increases ban risk.
  const [rate, setRate] = useState(12);
  const [file, setFile] = useState<File | null>(null);
  const [validation, setValidation] = useState<CsvValidation | null>(null);
  const [media, setMedia] = useState<{ id: string; filename: string; type: MediaKind } | null>(null);
  const [uploading, setUploading] = useState(false);

  async function onFile(e: React.ChangeEvent<HTMLInputElement>) {
    const f = e.target.files?.[0];
    if (!f) return;
    setFile(f);
    try {
      setValidation(await api.bulkValidateCsv(f));
    } catch (err: any) {
      toast.error(err?.message ?? 'Could not validate CSV');
      setValidation(null);
    }
  }

  async function onMedia(e: React.ChangeEvent<HTMLInputElement>) {
    const f = e.target.files?.[0];
    if (!f) return;
    const type = mediaKind(f.type);
    if (!type) {
      toast.error(`Unsupported attachment type: ${f.type || 'unknown'}`);
      e.target.value = '';
      return;
    }
    setUploading(true);
    try {
      // Upload once to the media library; the job stores only the id, and the worker resolves a
      // fresh signed URL per recipient.
      const up = await api.mediaUpload(f);
      setMedia({ id: up.media_id, filename: up.filename ?? f.name, type });
    } catch (err: any) {
      toast.error(err?.message ?? 'Upload failed');
    } finally {
      setUploading(false);
      e.target.value = '';
    }
  }

  const create = useMutation({
    mutationFn: () =>
      api.bulkCreateFromCsv({
        device_id: deviceId || connected[0]?.id || '',
        name: name.trim(),
        template_text: template,
        rate_per_min: rate,
        file: file!,
        ...(media ? { media_id: media.id, media_type: media.type, media_filename: media.filename } : {}),
      }),
    onSuccess: () => {
      toast.success('Bulk job created — processing started');
      setName(''); setTemplate(''); setFile(null); setValidation(null); setMedia(null);
      onCreated();
    },
    onError: (e: any) => toast.error(e?.message ?? 'Failed to create job'),
  });

  const ta = 'w-full rounded-md border border-input bg-background px-3 py-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring';

  return (
    <Dialog open={open} onClose={onClose} title="New bulk job" description="Upload a CSV of recipients and a message template.">
      <div className="space-y-4">
        <div className="space-y-2">
          <Label>From device</Label>
          <select value={deviceId || connected[0]?.id || ''} onChange={(e) => setDeviceId(e.target.value)} className="h-10 w-full rounded-md border border-input bg-background px-3 text-sm">
            {connected.length === 0 && <option value="">No connected device</option>}
            {connected.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
          </select>
        </div>
        <div className="space-y-2">
          <Label htmlFor="jn">Job name</Label>
          <Input id="jn" value={name} onChange={(e) => setName(e.target.value)} placeholder="July promo" />
        </div>
        <div className="space-y-2">
          <Label htmlFor="tpl">{media ? 'Caption (optional)' : 'Message template'}</Label>
          <textarea id="tpl" rows={3} value={template} onChange={(e) => setTemplate(e.target.value)} className={ta} placeholder={'Hi {{first_name}}, welcome aboard!'} />
          <p className="text-xs text-muted-foreground">Use <code>{'{{column}}'}</code> placeholders from your CSV columns.</p>
        </div>

        <div className="space-y-2">
          <Label>Attachment (optional)</Label>
          {media ? (
            <div className="flex items-center gap-3 rounded-md border border-border bg-muted/30 p-3">
              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-md bg-primary/10">
                <Paperclip className="h-4 w-4 text-primary" />
              </div>
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-medium">{media.filename}</p>
                <p className="text-xs text-muted-foreground">sent as {media.type}</p>
              </div>
              <button
                type="button"
                onClick={() => setMedia(null)}
                className="rounded-md p-1.5 text-muted-foreground hover:bg-accent hover:text-foreground"
                aria-label="Remove attachment"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          ) : (
            <label className="flex cursor-pointer items-center justify-center gap-2 rounded-md border border-dashed border-border py-4 text-sm text-muted-foreground hover:bg-accent">
              <input
                type="file"
                className="hidden"
                accept="image/*,video/*,audio/*,application/pdf"
                disabled={uploading}
                onChange={onMedia}
              />
              <Paperclip className="h-4 w-4" />
              {uploading ? 'Uploading…' : 'Attach an image, video, audio or PDF'}
            </label>
          )}
          <p className="text-xs text-muted-foreground">
            Uploaded once to your media library and re-attached per recipient — the link cannot
            expire mid-campaign.
          </p>
        </div>
        <div className="space-y-2">
          <Label>Recipients CSV</Label>
          <label className="flex cursor-pointer items-center justify-center gap-2 rounded-md border border-dashed border-border py-6 text-sm text-muted-foreground hover:bg-accent">
            <input type="file" accept=".csv,text/csv" className="hidden" onChange={onFile} />
            <Upload className="h-4 w-4" /> {file ? file.name : 'Choose a CSV file'}
          </label>
          {validation && (
            <div className={`rounded-md border p-3 text-xs ${validation.valid ? 'border-emerald-500/40 bg-emerald-500/10' : 'border-destructive/40 bg-destructive/10'}`}>
              <p className="font-medium">{validation.valid ? `${validation.row_count} valid recipient(s)` : 'CSV invalid'}</p>
              {validation.columns.length > 0 && <p className="mt-1 text-muted-foreground">Columns: {validation.columns.join(', ')}</p>}
              {validation.errors.slice(0, 4).map((err, i) => <p key={i} className="mt-1 text-destructive">{err}</p>)}
            </div>
          )}
        </div>
        <div className="space-y-2">
          <Label htmlFor="rate">Rate limit (messages / minute)</Label>
          <Input id="rate" type="number" min={1} max={600} value={rate} onChange={(e) => setRate(Number(e.target.value))} />
          <p className="text-xs text-muted-foreground">
            10–15 is the safer range for a warmed number. Higher rates raise the risk of the
            WhatsApp account being banned.
          </p>
        </div>
        <Button
          className="w-full"
          loading={create.isPending}
          // With an attachment the caption may legitimately be empty, so text is only required
          // for a plain-text job.
          disabled={!name.trim() || (!template.trim() && !media) || !file || !validation?.valid || !connected.length}
          onClick={() => create.mutate()}
        >
          Create job{validation?.valid ? ` (${validation.row_count} recipients)` : ''}
        </Button>
      </div>
    </Dialog>
  );
}
