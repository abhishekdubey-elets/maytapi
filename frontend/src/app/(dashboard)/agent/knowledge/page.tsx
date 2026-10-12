'use client';

import { useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { BookOpen, FileText, Search, Trash2, Upload } from 'lucide-react';
import { toast } from 'sonner';
import { api } from '@/lib/api';
import type { KnowledgeDocument } from '@/lib/agent-types';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Dialog } from '@/components/ui/dialog';
import { Input, Label } from '@/components/ui/input';
import { Table, THead, TR, TH, TD } from '@/components/ui/table';
import { EmptyState, PageHeader, PageLoader } from '@/components/ui/misc';
import { formatBytes, formatDate } from '@/lib/utils';
import {
  AgentStatusBadge,
  QueryError,
  ReadOnlyNotice,
  errorMessage,
  isForbidden,
  useAgentPerms,
  useMutationError,
} from '@/components/agent/shared';

const ACCEPT = '.pdf,.txt,.md,.markdown,.docx,application/pdf,text/plain,text/markdown,application/vnd.openxmlformats-officedocument.wordprocessingml.document';
const ALLOWED_EXT = ['pdf', 'txt', 'md', 'markdown', 'docx'];

export default function AgentKnowledgePage() {
  const qc = useQueryClient();
  const { canWrite } = useAgentPerms();
  const onError = useMutationError('write');
  const fileRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState('');
  const [deleting, setDeleting] = useState<KnowledgeDocument | null>(null);

  const docs = useQuery({
    queryKey: ['agent', 'documents'],
    queryFn: () => api.agent.documents({ limit: 200 }),
    // Poll while any document is still being embedded.
    refetchInterval: (q) => (q.state.data?.data.some((d) => d.status === 'processing') ? 3000 : false),
  });

  const upload = useMutation({
    mutationFn: () => api.agent.uploadDocument(file!, title.trim() || undefined),
    onSuccess: (d) => {
      toast.success(d.status === 'failed' ? `Uploaded, but processing failed: ${d.error ?? 'unknown error'}` : 'Document uploaded');
      setFile(null);
      setTitle('');
      if (fileRef.current) fileRef.current.value = '';
      qc.invalidateQueries({ queryKey: ['agent', 'documents'] });
    },
    onError,
  });

  const remove = useMutation({
    mutationFn: (id: string) => api.agent.deleteDocument(id),
    onSuccess: (r) => {
      toast.success(r.message);
      setDeleting(null);
      qc.invalidateQueries({ queryKey: ['agent', 'documents'] });
    },
    onError,
  });

  function onPick(e: React.ChangeEvent<HTMLInputElement>) {
    const f = e.target.files?.[0] ?? null;
    if (f) {
      const ext = f.name.split('.').pop()?.toLowerCase() ?? '';
      if (!ALLOWED_EXT.includes(ext)) {
        toast.error('Unsupported file type. Upload a PDF, TXT, MD or DOCX file.');
        e.target.value = '';
        return;
      }
    }
    setFile(f);
  }

  const rows = docs.data?.data ?? [];

  return (
    <div>
      <PageHeader title="Knowledge base" description="Documents the agent can search to answer questions about your business" />

      <div className="grid gap-6 xl:grid-cols-3">
        <div className="space-y-6 xl:col-span-2">
          <Card>
            <CardHeader>
              <CardTitle>Upload a document</CardTitle>
              <CardDescription>PDF, TXT, Markdown or DOCX. Documents are chunked and embedded for semantic search.</CardDescription>
            </CardHeader>
            <CardContent>
              {!canWrite && <ReadOnlyNotice what="upload or delete documents" />}
              <form
                className="grid gap-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (file) upload.mutate();
                }}
              >
                <div className="space-y-2">
                  <Label htmlFor="kb-file">File</Label>
                  <Input
                    id="kb-file"
                    ref={fileRef}
                    type="file"
                    accept={ACCEPT}
                    onChange={onPick}
                    disabled={!canWrite}
                    className="cursor-pointer file:mr-3 file:border-0 file:bg-transparent file:text-sm file:font-medium"
                  />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="kb-title">Title (optional)</Label>
                  <Input
                    id="kb-title"
                    value={title}
                    maxLength={300}
                    onChange={(e) => setTitle(e.target.value)}
                    placeholder={file ? file.name.replace(/\.[^.]+$/, '') : 'Defaults to the file name'}
                    disabled={!canWrite}
                  />
                </div>
                <Button type="submit" disabled={!canWrite || !file} loading={upload.isPending}>
                  <Upload className="h-4 w-4" /> Upload
                </Button>
              </form>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Documents</CardTitle>
            </CardHeader>
            <CardContent>
              {docs.isLoading ? (
                <PageLoader />
              ) : docs.error ? (
                <QueryError error={docs.error} onRetry={() => docs.refetch()} />
              ) : rows.length === 0 ? (
                <EmptyState
                  icon={<BookOpen className="h-8 w-8" />}
                  title="No documents yet"
                  description="Upload price lists, FAQs, policies or product sheets so the agent can answer accurately."
                />
              ) : (
                <Table>
                  <THead>
                    <TR>
                      <TH>Title</TH>
                      <TH>Status</TH>
                      <TH>Chunks</TH>
                      <TH>Size</TH>
                      <TH>Added</TH>
                      <TH />
                    </TR>
                  </THead>
                  <tbody>
                    {rows.map((d) => (
                      <TR key={d.id}>
                        <TD className="max-w-[280px]">
                          <div className="flex items-center gap-2">
                            <FileText className="h-4 w-4 shrink-0 text-muted-foreground" />
                            <div className="min-w-0">
                              <p className="truncate font-medium">{d.title}</p>
                              {d.filename && <p className="truncate text-[11px] text-muted-foreground">{d.filename}</p>}
                              {d.error && <p className="truncate text-[11px] text-destructive" title={d.error}>{d.error}</p>}
                            </div>
                          </div>
                        </TD>
                        <TD>
                          <AgentStatusBadge status={d.status} />
                        </TD>
                        <TD className="text-muted-foreground">{d.chunk_count}</TD>
                        <TD className="text-muted-foreground">{formatBytes(d.size_bytes)}</TD>
                        <TD className="text-muted-foreground">{formatDate(d.created_at)}</TD>
                        <TD className="text-right">
                          <Button size="sm" variant="ghost" disabled={!canWrite} onClick={() => setDeleting(d)} aria-label="Delete document">
                            <Trash2 className="h-4 w-4 text-destructive" />
                          </Button>
                        </TD>
                      </TR>
                    ))}
                  </tbody>
                </Table>
              )}
            </CardContent>
          </Card>
        </div>

        <SearchCard />
      </div>

      <Dialog
        open={!!deleting}
        onClose={() => setDeleting(null)}
        title="Delete document?"
        description={deleting ? `"${deleting.title}" and all its chunks will be removed. The agent will no longer use it.` : ''}
      >
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={() => setDeleting(null)}>
            Cancel
          </Button>
          <Button variant="destructive" loading={remove.isPending} onClick={() => deleting && remove.mutate(deleting.id)}>
            Delete
          </Button>
        </div>
      </Dialog>
    </div>
  );
}

function SearchCard() {
  const [query, setQuery] = useState('');
  const search = useMutation({
    mutationFn: (q: string) => api.agent.searchKnowledge({ query: q, top_k: 5 }),
    onError: (e) => toast.error(isForbidden(e) ? "You don't have permission to search (agent:read)." : errorMessage(e, 'Search failed')),
  });

  return (
    <Card className="h-fit">
      <CardHeader>
        <CardTitle>Test search</CardTitle>
        <CardDescription>See which passages the agent would retrieve for a question.</CardDescription>
      </CardHeader>
      <CardContent>
        <form
          className="flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            const q = query.trim();
            if (q.length < 2) return toast.error('Enter at least 2 characters');
            search.mutate(q);
          }}
        >
          <Input value={query} maxLength={500} onChange={(e) => setQuery(e.target.value)} placeholder="Do you deliver on Sundays?" />
          <Button type="submit" size="icon" loading={search.isPending} aria-label="Search">
            {!search.isPending && <Search className="h-4 w-4" />}
          </Button>
        </form>

        {search.data && (
          <div className="mt-4 space-y-3">
            {search.data.results.length === 0 ? (
              <p className="py-6 text-center text-sm text-muted-foreground">No matching passages.</p>
            ) : (
              search.data.results.map((r) => (
                <div key={r.chunk_id} className="rounded-md border border-border p-3">
                  <div className="flex items-center justify-between gap-2">
                    <p className="truncate text-sm font-medium">{r.document_title}</p>
                    <span className="shrink-0 rounded bg-primary/10 px-1.5 py-0.5 text-[11px] font-medium text-primary">
                      {(r.similarity * 100).toFixed(1)}%
                    </span>
                  </div>
                  <p className="mt-1 line-clamp-4 whitespace-pre-wrap text-xs text-muted-foreground">{r.content}</p>
                  <p className="mt-1 text-[10px] text-muted-foreground">chunk #{r.chunk_index + 1}</p>
                </div>
              ))
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
