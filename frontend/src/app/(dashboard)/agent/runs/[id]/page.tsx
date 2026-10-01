'use client';

import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { ArrowLeft, MessagesSquare } from 'lucide-react';
import { api } from '@/lib/api';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { PageHeader, PageLoader } from '@/components/ui/misc';
import { formatDate } from '@/lib/utils';
import { RunCard } from '@/components/agent/run-detail';
import { QueryError } from '@/components/agent/shared';

export default function AgentRunDetailPage() {
  const { id } = useParams<{ id: string }>();
  const run = useQuery({
    queryKey: ['agent', 'run', id],
    queryFn: () => api.agent.run(id),
    // Keep polling while the run is still executing.
    refetchInterval: (q) => (q.state.data?.status === 'running' ? 3000 : false),
  });

  return (
    <div>
      <Link href="/agent/runs" className="mb-4 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="h-4 w-4" /> Runs
      </Link>
      {run.isLoading ? (
        <PageLoader />
      ) : run.error || !run.data ? (
        <QueryError error={run.error} onRetry={() => run.refetch()} />
      ) : (
        <>
          <PageHeader
            title="Run details"
            description={
              <>
                <span className="font-mono text-xs">{run.data.id}</span> · started {formatDate(run.data.started_at)}
                {run.data.finished_at && <> · finished {formatDate(run.data.finished_at)}</>}
              </>
            }
            action={
              run.data.conversation_id && (
                <Link
                  href={`/agent/conversations/${run.data.conversation_id}`}
                  className="inline-flex items-center gap-1 text-sm text-primary hover:underline"
                >
                  <MessagesSquare className="h-4 w-4" /> Open conversation
                </Link>
              )
            }
          />
          <RunCard run={run.data} steps={run.data.steps} toolCalls={run.data.tool_calls} showLink={false} />
          {run.data.reply_text && (
            <Card className="mt-6">
              <CardHeader>
                <CardTitle className="text-base">Reply</CardTitle>
              </CardHeader>
              <CardContent>
                <p className="whitespace-pre-wrap break-words text-sm">{run.data.reply_text}</p>
              </CardContent>
            </Card>
          )}
        </>
      )}
    </div>
  );
}
