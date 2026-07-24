import type { Metadata } from 'next';
import './globals.css';
import { Providers } from '@/lib/providers';

const DESCRIPTION =
  'Self-hosted WhatsApp API platform. Link devices by QR, send every message type through one REST '
  + 'API, and receive HMAC-signed webhooks. Bulk campaigns, media storage, analytics and audit logging.';

export const metadata: Metadata = {
  // Landing page keeps the bare brand; inner pages get "<Page> · OpenMaytapi".
  title: { default: 'OpenMaytapi — WhatsApp API for developers', template: '%s · OpenMaytapi' },
  description: DESCRIPTION,
  applicationName: 'OpenMaytapi',
  openGraph: {
    title: 'OpenMaytapi — WhatsApp API for developers',
    description: DESCRIPTION,
    type: 'website',
    siteName: 'OpenMaytapi',
  },
  twitter: { card: 'summary_large_image', title: 'OpenMaytapi', description: DESCRIPTION },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body>
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
