'use client';

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useRef, useState } from 'react';
import { Upload, Download, ImageIcon, FileText, Film, Music, File as FileIcon } from 'lucide-react';
import { toast } from 'sonner';
import { api } from '@/lib/api';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { EmptyState, PageHeader, PageLoader } from '@/components/ui/misc';
import { cn, formatBytes, formatDate } from '@/lib/utils';
import type { MediaItem } from '@/lib/types';

const FILTERS = [
  { label: 'All', value: '' },
  { label: 'Images', value: 'image/' },
  { label: 'Video', value: 'video/' },
  { label: 'Audio', value: 'audio/' },
  { label: 'Documents', value: 'application/' },
];

function iconFor(mime: string) {
  if (mime.startsWith('image/')) return ImageIcon;
  if (mime.startsWith('video/')) return Film;
  if (mime.startsWith('audio/')) return Music;
  if (mime.startsWith('application/pdf') || mime.startsWith('text/')) return FileText;
  return FileIcon;
}

export default function MediaPage() {
  const qc = useQueryClient();
  const [filter, setFilter] = useState('');
  const [uploading, setUploading] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const media = useQuery({ queryKey: ['media', filter], queryFn: () => api.mediaList(filter || undefined) });

  async function onUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const f = e.target.files?.[0];
    if (!f) return;
    setUploading(true);
    try {
      await api.mediaUpload(f);
      toast.success(`Uploaded ${f.name}`);
      qc.invalidateQueries({ queryKey: ['media'] });
    } catch (err: any) {
      toast.error(err?.message ?? 'Upload failed');
    } finally {
      setUploading(false);
      e.target.value = '';
    }
  }

  return (
    <div>
      <input ref={fileRef} type="file" className="hidden" onChange={onUpload} />
      <PageHeader
        title="Media"
        description="Files uploaded via the API and media received on WhatsApp"
        action={
          <Button loading={uploading} onClick={() => fileRef.current?.click()}>
            <Upload className="h-4 w-4" /> Upload
          </Button>
        }
      />

      <div className="mb-4 flex flex-wrap gap-1 rounded-lg bg-muted p-1">
        {FILTERS.map((f) => (
          <button
            key={f.value}
            onClick={() => setFilter(f.value)}
            className={cn(
              'rounded-md px-3 py-1.5 text-sm font-medium transition-colors',
              filter === f.value ? 'bg-card shadow-sm' : 'text-muted-foreground hover:text-foreground',
            )}
          >
            {f.label}
          </button>
        ))}
      </div>

      {media.isLoading ? (
        <PageLoader />
      ) : !media.data?.data.length ? (
        <EmptyState
          icon={<ImageIcon className="h-8 w-8" />}
          title="No media yet"
          description="Upload a file, or receive media on a connected WhatsApp device — it'll appear here."
        />
      ) : (
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
          {media.data.data.map((m) => (
            <MediaCard key={m.id} m={m} />
          ))}
        </div>
      )}
    </div>
  );
}

function MediaCard({ m }: { m: MediaItem }) {
  const Icon = iconFor(m.mime_type);
  // Photos/stickers received on WhatsApp usually have no file name.
  const [kind, ext] = (m.mime_type || 'file').split('/');
  const name = m.filename || `${kind}-${m.id.slice(0, 8)}${ext ? `.${ext.split(';')[0]}` : ''}`;

  async function download() {
    try {
      // Fetch through the authenticated client, then hand the blob to the browser.
      const url = await api.mediaBlobUrl(m.id);
      const a = document.createElement('a');
      a.href = url;
      a.download = name;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 10_000);
    } catch (e: any) {
      toast.error(e?.message ?? 'Download failed');
    }
  }

  return (
    <Card className="overflow-hidden">
      <div className="flex h-32 items-center justify-center bg-muted/40">
        <Icon className="h-10 w-10 text-muted-foreground" />
      </div>
      <div className="space-y-1 p-3">
        <p className="truncate text-sm font-medium" title={name}>{name}</p>
        <p className="text-xs text-muted-foreground">
          {m.mime_type.split('/')[1] ?? m.mime_type} · {formatBytes(m.size_bytes)}
        </p>
        <p className="text-[11px] text-muted-foreground">{formatDate(m.created_at)}</p>
        <button onClick={download} className="mt-2 inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline">
          <Download className="h-3 w-3" /> Download
        </button>
      </div>
    </Card>
  );
}
