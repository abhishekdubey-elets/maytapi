'use client';

import { useEffect } from 'react';
import { useRouter } from 'next/navigation';
import { tokens } from '@/lib/api';
import { PageLoader } from '@/components/ui/misc';

export default function IndexPage() {
  const router = useRouter();
  useEffect(() => {
    router.replace(tokens.access ? '/dashboard' : '/login');
  }, [router]);
  return <PageLoader />;
}
