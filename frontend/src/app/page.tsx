'use client';

import Link from 'next/link';
import { useEffect, useState } from 'react';
import {
  ArrowRight,
  BarChart3,
  Check,
  Gauge,
  ImageIcon,
  KeyRound,
  Layers,
  MessageCircle,
  Radio,
  RefreshCw,
  ScrollText,
  Send,
  Shield,
  ShieldCheck,
  Smartphone,
  Terminal,
  Users,
  Webhook,
  Zap,
} from 'lucide-react';
import { tokens } from '@/lib/api';
import { Button } from '@/components/ui/button';
import { ThemeToggle } from '@/components/theme-toggle';
import { Reveal } from '@/components/landing/reveal';
import { cn } from '@/lib/utils';

/* ------------------------------------------------------------------ hero terminal */

const REQUEST_LINES = [
  { t: 'curl -X POST https://your-host/api/v1/messages/sendMessage \\', c: 'text-foreground' },
  { t: '  -H "Authorization: Bearer om_live_••••" \\', c: 'text-muted-foreground' },
  { t: '  -d \'{"device_id":"d_92f1","to":"919205054719",', c: 'text-muted-foreground' },
  { t: '       "text":"Your order #1841 has shipped"}\'', c: 'text-muted-foreground' },
];

/** Types the request out line by line; jumps to the finished state under reduced-motion. */
function useTypewriter(lines: { t: string }[], enabled: boolean) {
  const [line, setLine] = useState(0);
  const [col, setCol] = useState(0);
  const done = !enabled || line >= lines.length;

  useEffect(() => {
    if (!enabled || line >= lines.length) return;
    const current = lines[line].t;
    if (col >= current.length) {
      const t = setTimeout(() => {
        setLine((l) => l + 1);
        setCol(0);
      }, 160);
      return () => clearTimeout(t);
    }
    // 3 chars per tick — long lines finish quickly without reading as a stutter.
    const t = setTimeout(() => setCol((c) => c + 3), 18);
    return () => clearTimeout(t);
  }, [enabled, line, col, lines]);

  return { line, col, done };
}

function HeroTerminal() {
  const [animate, setAnimate] = useState(false);
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setMounted(true);
    setAnimate(!window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  }, []);

  const active = mounted && animate;
  const { line, col, done } = useTypewriter(REQUEST_LINES, active);

  return (
    <div className="relative">
      <div className="overflow-hidden rounded-xl border border-border/70 bg-card/80 shadow-2xl shadow-primary/5 backdrop-blur">
        <div className="flex items-center gap-2 border-b border-border/70 bg-muted/40 px-4 py-2.5">
          <span className="h-2.5 w-2.5 rounded-full bg-destructive/70" />
          <span className="h-2.5 w-2.5 rounded-full bg-warning/70" />
          <span className="h-2.5 w-2.5 rounded-full bg-success/70" />
          <span className="ml-2 flex items-center gap-1.5 text-xs text-muted-foreground">
            <Terminal className="h-3.5 w-3.5" /> send a message
          </span>
        </div>

        <pre className="overflow-x-auto p-4 font-mono text-[12.5px] leading-relaxed sm:text-[13px]">
          <code>
            {REQUEST_LINES.map((l, i) => {
              const text = !active || i < line ? l.t : i === line ? l.t.slice(0, col) : '';
              if (active && i > line) return null;
              return (
                <div key={i} className={l.c}>
                  {i === 0 && <span className="mr-1.5 select-none text-primary">$</span>}
                  {text}
                  {active && i === line && (
                    <span className="ml-0.5 inline-block h-[1.05em] w-[7px] translate-y-[2px] animate-pulse bg-primary" />
                  )}
                </div>
              );
            })}
          </code>
        </pre>

        <div
          className={cn(
            'border-t border-border/70 bg-muted/20 px-4 py-3 font-mono text-[12.5px] transition-all duration-500',
            done ? 'translate-y-0 opacity-100' : 'pointer-events-none translate-y-2 opacity-0',
          )}
        >
          <div className="mb-1 flex items-center gap-2 text-xs text-muted-foreground">
            <span className="relative flex h-2 w-2">
              <span className="absolute inline-flex h-full w-full animate-pulse-ring rounded-full bg-success" />
              <span className="relative inline-flex h-2 w-2 rounded-full bg-success" />
            </span>
            200 OK
          </div>
          <div className="text-muted-foreground">
            {'{ '}
            <span className="text-primary">&quot;status&quot;</span>:{' '}
            <span className="text-success">&quot;sent&quot;</span>,{' '}
            <span className="text-primary">&quot;message_id&quot;</span>: &quot;4369c9a2&quot; {'}'}
          </div>
        </div>
      </div>

      {/* the "effect" half of the story */}
      <div
        className={cn(
          'absolute -bottom-10 -right-3 w-[248px] animate-float rounded-xl border border-border/70 bg-card p-3 shadow-xl transition-all duration-700 sm:-right-8',
          done ? 'translate-y-0 opacity-100' : 'translate-y-4 opacity-0',
        )}
      >
        <div className="mb-2 flex items-center gap-2">
          <div className="flex h-7 w-7 items-center justify-center rounded-full bg-primary/15">
            <MessageCircle className="h-4 w-4 text-primary" />
          </div>
          <div className="text-xs font-medium">WhatsApp</div>
          <div className="ml-auto text-[10px] text-muted-foreground">now</div>
        </div>
        <div className="rounded-lg rounded-tl-sm bg-primary/10 px-3 py-2 text-[12.5px] leading-snug">
          Your order #1841 has shipped
        </div>
        <div className="mt-1 flex items-center justify-end gap-1 text-[10px] text-muted-foreground">
          delivered
          <Check className="h-3 w-3 text-primary" />
          <Check className="-ml-2 h-3 w-3 text-primary" />
        </div>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ content */

const FEATURES = [
  {
    icon: Smartphone,
    title: 'Multi-device sessions',
    body: 'Link phones by QR and run many numbers side by side, with live connection state, heartbeat monitoring and automatic reaping of stale sessions.',
  },
  {
    icon: Send,
    title: '11 message types',
    body: 'Text, image, video, audio, documents, location, contacts, polls, stickers, reactions and typing indicators — one consistent REST shape for each.',
  },
  {
    icon: Layers,
    title: 'Bulk campaigns',
    body: 'Upload a CSV, see per-row validation errors before anything sends, then pause, resume or cancel mid-flight with per-recipient results.',
  },
  {
    icon: Webhook,
    title: 'Signed webhooks',
    body: 'HMAC-signed deliveries with a timestamped signature, eight-step exponential backoff, dead-lettering, and one-click replay of any delivery.',
  },
  {
    icon: ImageIcon,
    title: 'Media library',
    body: 'Inbound and outbound media on S3-compatible storage, de-duplicated by checksum and served through authenticated download links.',
  },
  {
    icon: BarChart3,
    title: 'Analytics & usage',
    body: 'Message volume, delivery outcomes and per-organization usage metering, with quota enforcement built into the send path.',
  },
  {
    icon: Users,
    title: 'Teams & roles',
    body: 'Multi-tenant organizations with role-based permissions, email invitations and per-member access control.',
  },
  {
    icon: KeyRound,
    title: 'Scoped API keys',
    body: 'Issue, rotate and revoke a key per integration, with per-key usage visibility and prefix-based identification.',
  },
  {
    icon: ScrollText,
    title: 'Audit trail',
    body: 'Every state-changing action recorded immutably — who did what, from which IP, and when. Filterable from the dashboard.',
  },
];

const STATS = [
  { v: '98', l: 'REST endpoints' },
  { v: '11', l: 'message types' },
  { v: '8', l: 'retry attempts' },
  { v: 'TOTP', l: '2FA built in' },
];

const STEPS = [
  {
    n: '01',
    icon: Smartphone,
    title: 'Link a device',
    body: 'Scan a QR from the dashboard. The session persists and reconnects on its own — no phone-tethering hacks.',
  },
  {
    n: '02',
    icon: Terminal,
    title: 'Call the API',
    body: 'One authenticated POST sends anything. Idempotency keys mean a retried request never double-sends.',
  },
  {
    n: '03',
    icon: Radio,
    title: 'Receive events',
    body: 'Inbound messages, delivery receipts and connection changes reach your endpoint — signed, and retried until acknowledged.',
  },
];

const SAFETY = [
  'Per-message pacing instead of bursts',
  'Randomised jitter on every interval',
  'Configurable daily cap per device',
  'Automatic deferral to the next day',
];

const TRUST = [
  { icon: Shield, t: 'HMAC-signed webhooks' },
  { icon: KeyRound, t: 'Scoped API keys' },
  { icon: Zap, t: 'Idempotent sends' },
  { icon: ScrollText, t: 'Immutable audit log' },
  { icon: Users, t: 'Role-based access' },
];

export default function LandingPage() {
  const [authed, setAuthed] = useState(false);

  // localStorage is client-only — read after mount so SSR and first paint agree.
  useEffect(() => setAuthed(!!tokens.access), []);

  return (
    <div className="relative min-h-screen overflow-x-hidden bg-background">
      {/* ambient background */}
      <div aria-hidden className="pointer-events-none fixed inset-0 -z-10 overflow-hidden">
        <div className="absolute -left-40 -top-40 h-[520px] w-[520px] animate-drift rounded-full bg-primary/20 blur-[120px]" />
        <div
          className="absolute -right-32 top-1/4 h-[440px] w-[440px] animate-drift rounded-full bg-emerald-400/15 blur-[120px]"
          style={{ animationDelay: '-6s' }}
        />
        <div
          className="absolute bottom-0 left-1/3 h-[380px] w-[380px] animate-drift rounded-full bg-teal-400/10 blur-[120px]"
          style={{ animationDelay: '-12s' }}
        />
        <div className="absolute inset-0 bg-[linear-gradient(to_right,hsl(var(--border))_1px,transparent_1px),linear-gradient(to_bottom,hsl(var(--border))_1px,transparent_1px)] bg-[size:56px_56px] opacity-[0.18] [mask-image:radial-gradient(ellipse_at_center,black,transparent_75%)]" />
      </div>

      {/* header */}
      <header className="sticky top-0 z-50 border-b border-border/60 bg-background/70 backdrop-blur-xl">
        <div className="mx-auto flex h-16 max-w-6xl items-center gap-3 px-4 sm:px-6">
          <Link href="/" className="flex items-center gap-2">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary text-primary-foreground">
              <MessageCircle className="h-5 w-5" />
            </div>
            <span className="text-lg font-semibold tracking-tight">OpenMaytapi</span>
          </Link>

          <nav className="ml-6 hidden items-center gap-6 text-sm text-muted-foreground md:flex">
            <a href="#features" className="transition-colors hover:text-foreground">Features</a>
            <a href="#how" className="transition-colors hover:text-foreground">How it works</a>
            <a href="#deliverability" className="transition-colors hover:text-foreground">Deliverability</a>
          </nav>

          <div className="ml-auto flex items-center gap-2">
            <ThemeToggle />
            {authed ? (
              <Link href="/dashboard">
                <Button size="sm">
                  Go to dashboard <ArrowRight className="h-4 w-4" />
                </Button>
              </Link>
            ) : (
              <>
                <Link href="/login" className="hidden sm:block">
                  <Button size="sm" variant="ghost">Sign in</Button>
                </Link>
                <Link href="/register">
                  <Button size="sm">Get started</Button>
                </Link>
              </>
            )}
          </div>
        </div>
      </header>

      {/* hero */}
      <section className="mx-auto max-w-6xl px-4 pb-28 pt-16 sm:px-6 sm:pt-24">
        <div className="grid items-center gap-16 lg:grid-cols-2 lg:gap-10">
          <div>
            <Reveal>
              <span className="inline-flex items-center gap-2 rounded-full border border-border/70 bg-card/60 px-3 py-1 text-xs text-muted-foreground backdrop-blur">
                <span className="relative flex h-1.5 w-1.5">
                  <span className="absolute inline-flex h-full w-full animate-pulse-ring rounded-full bg-primary" />
                  <span className="relative inline-flex h-1.5 w-1.5 rounded-full bg-primary" />
                </span>
                Self-hosted WhatsApp API — you own the data
              </span>
            </Reveal>

            <Reveal delay={80}>
              <h1 className="mt-6 text-4xl font-bold leading-[1.08] tracking-tight sm:text-5xl lg:text-6xl">
                WhatsApp messaging,{' '}
                <span className="animate-gradient-pan bg-[linear-gradient(110deg,hsl(var(--primary)),#34d399,hsl(var(--primary)))] bg-[length:200%_auto] bg-clip-text text-transparent">
                  built for developers
                </span>
              </h1>
            </Reveal>

            <Reveal delay={160}>
              <p className="mt-6 max-w-xl text-base leading-relaxed text-muted-foreground sm:text-lg">
                Link phones by QR, send any message type through one REST API, and receive signed
                webhooks for everything that happens. Bulk campaigns, media storage, analytics and
                audit logging — running on your own infrastructure.
              </p>
            </Reveal>

            <Reveal delay={240}>
              <div className="mt-8 flex flex-col gap-3 sm:flex-row">
                <Link href={authed ? '/dashboard' : '/register'}>
                  <Button size="lg" className="group w-full sm:w-auto">
                    {authed ? 'Open dashboard' : 'Start building'}
                    <ArrowRight className="h-4 w-4 transition-transform group-hover:translate-x-0.5" />
                  </Button>
                </Link>
                <a href="#how">
                  <Button size="lg" variant="outline" className="w-full sm:w-auto">
                    See how it works
                  </Button>
                </a>
              </div>
            </Reveal>

            <Reveal delay={320}>
              <div className="mt-8 flex flex-wrap items-center gap-x-5 gap-y-2 text-xs text-muted-foreground">
                {['No per-message fees', 'Docker-compose deploy', 'Apache-2.0'].map((t) => (
                  <span key={t} className="flex items-center gap-1.5">
                    <Check className="h-3.5 w-3.5 text-primary" /> {t}
                  </span>
                ))}
              </div>
            </Reveal>
          </div>

          <Reveal delay={200} className="lg:pl-4">
            <HeroTerminal />
          </Reveal>
        </div>

        <Reveal delay={120}>
          <div className="mt-32 grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-border/70 bg-border/70 sm:grid-cols-4">
            {STATS.map((s) => (
              <div key={s.l} className="bg-card/70 px-4 py-6 text-center backdrop-blur">
                <div className="text-2xl font-bold tracking-tight text-primary sm:text-3xl">{s.v}</div>
                <div className="mt-1 text-xs text-muted-foreground">{s.l}</div>
              </div>
            ))}
          </div>
        </Reveal>
      </section>

      {/* features */}
      <section id="features" className="mx-auto max-w-6xl scroll-mt-20 px-4 py-24 sm:px-6">
        <Reveal className="mx-auto max-w-2xl text-center">
          <h2 className="text-3xl font-bold tracking-tight sm:text-4xl">Everything the platform does</h2>
          <p className="mt-4 text-muted-foreground">
            Not a wrapper around a send endpoint — a full control plane with the operational pieces
            you would otherwise build yourself.
          </p>
        </Reveal>

        <div className="mt-14 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {FEATURES.map((f, i) => (
            <Reveal key={f.title} delay={(i % 3) * 90}>
              <div className="group h-full rounded-xl border border-border/70 bg-card/60 p-6 backdrop-blur transition-all duration-300 hover:-translate-y-1 hover:border-primary/40 hover:shadow-lg hover:shadow-primary/5">
                <div className="mb-4 flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary transition-transform duration-300 group-hover:scale-110">
                  <f.icon className="h-5 w-5" />
                </div>
                <h3 className="font-semibold tracking-tight">{f.title}</h3>
                <p className="mt-2 text-sm leading-relaxed text-muted-foreground">{f.body}</p>
              </div>
            </Reveal>
          ))}
        </div>
      </section>

      {/* how it works */}
      <section id="how" className="scroll-mt-20 border-y border-border/60 bg-muted/20 py-24">
        <div className="mx-auto max-w-6xl px-4 sm:px-6">
          <Reveal className="mx-auto max-w-2xl text-center">
            <h2 className="text-3xl font-bold tracking-tight sm:text-4xl">Live in three steps</h2>
            <p className="mt-4 text-muted-foreground">
              From a fresh install to a delivered message, without touching the phone again.
            </p>
          </Reveal>

          <div className="mt-14 grid gap-6 md:grid-cols-3">
            {STEPS.map((s, i) => (
              <Reveal key={s.n} delay={i * 110}>
                <div className="relative h-full rounded-xl border border-border/70 bg-card/70 p-6 backdrop-blur">
                  <div className="flex items-center gap-3">
                    <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary text-primary-foreground">
                      <s.icon className="h-5 w-5" />
                    </div>
                    <span className="font-mono text-2xl font-bold text-muted-foreground/30">{s.n}</span>
                  </div>
                  <h3 className="mt-4 font-semibold tracking-tight">{s.title}</h3>
                  <p className="mt-2 text-sm leading-relaxed text-muted-foreground">{s.body}</p>
                  {i < STEPS.length - 1 && (
                    <ArrowRight className="absolute -right-3 top-1/2 hidden h-5 w-5 -translate-y-1/2 text-border md:block" />
                  )}
                </div>
              </Reveal>
            ))}
          </div>
        </div>
      </section>

      {/* deliverability */}
      <section id="deliverability" className="mx-auto max-w-6xl scroll-mt-20 px-4 py-24 sm:px-6">
        <div className="grid items-center gap-12 lg:grid-cols-2">
          <Reveal>
            <span className="inline-flex items-center gap-2 rounded-full border border-warning/30 bg-warning/10 px-3 py-1 text-xs text-warning">
              <ShieldCheck className="h-3.5 w-3.5" /> Built-in guardrails
            </span>
            <h2 className="mt-6 text-3xl font-bold tracking-tight sm:text-4xl">
              Sending fast is easy. Not getting banned is the hard part.
            </h2>
            <p className="mt-5 leading-relaxed text-muted-foreground">
              Most tools hand you a throughput dial and wish you luck. Bulk sending here is paced
              per message with randomised jitter rather than fired in bursts, and every device is
              held to a daily ceiling that counts <em>all</em> outbound traffic — not just campaigns.
              Reach the cap and the job defers to tomorrow instead of pushing on.
            </p>
            <ul className="mt-7 space-y-3">
              {SAFETY.map((s, i) => (
                <Reveal as="li" key={s} delay={i * 70} className="flex items-start gap-3">
                  <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-primary/15">
                    <Check className="h-3 w-3 text-primary" />
                  </span>
                  <span className="text-sm text-muted-foreground">{s}</span>
                </Reveal>
              ))}
            </ul>
          </Reveal>

          <Reveal delay={140}>
            <div className="rounded-xl border border-border/70 bg-card/70 p-6 backdrop-blur">
              <div className="mb-5 flex items-center justify-between">
                <div className="flex items-center gap-2 text-sm font-medium">
                  <Gauge className="h-4 w-4 text-primary" /> Send pacing
                </div>
                <span className="rounded-md bg-muted px-2 py-0.5 font-mono text-[11px] text-muted-foreground">
                  12/min · cap 250
                </span>
              </div>

              {/* deliberately uneven heights + delays: the point is that no cadence repeats */}
              <div className="flex h-32 items-end gap-1.5">
                {[38, 62, 45, 71, 52, 84, 47, 66, 58, 76, 41, 69, 55, 80, 49, 63].map((h, i) => (
                  <div
                    key={i}
                    className="flex-1 origin-bottom animate-bar-grow rounded-sm bg-gradient-to-t from-primary/70 to-primary/25"
                    style={{ height: `${h}%`, animationDelay: `${i * 55}ms` }}
                  />
                ))}
              </div>
              <div className="mt-4 flex items-center justify-between border-t border-border/70 pt-4 text-xs text-muted-foreground">
                <span className="flex items-center gap-1.5">
                  <RefreshCw className="h-3.5 w-3.5 text-primary" /> irregular by design
                </span>
                <span>no two intervals alike</span>
              </div>
            </div>
          </Reveal>
        </div>
      </section>

      {/* trust strip */}
      <section className="border-y border-border/60 bg-muted/20 py-14">
        <div className="mx-auto max-w-6xl px-4 sm:px-6">
          <Reveal>
            <div className="flex flex-wrap items-center justify-center gap-x-10 gap-y-5 text-sm text-muted-foreground">
              {TRUST.map((x) => (
                <span key={x.t} className="flex items-center gap-2">
                  <x.icon className="h-4 w-4 text-primary" /> {x.t}
                </span>
              ))}
            </div>
          </Reveal>
        </div>
      </section>

      {/* CTA */}
      <section className="mx-auto max-w-6xl px-4 py-28 sm:px-6">
        <Reveal>
          <div className="relative overflow-hidden rounded-2xl border border-border/70 bg-card/70 px-6 py-16 text-center backdrop-blur sm:px-12">
            <div
              aria-hidden
              className="pointer-events-none absolute -top-24 left-1/2 h-64 w-[560px] -translate-x-1/2 rounded-full bg-primary/20 blur-[100px]"
            />
            <h2 className="relative text-3xl font-bold tracking-tight sm:text-4xl">
              Ship your first message today
            </h2>
            <p className="relative mx-auto mt-4 max-w-lg text-muted-foreground">
              Bring the stack up with a single compose command, link a device, and start sending.
            </p>
            <div className="relative mt-8 flex flex-col items-center justify-center gap-3 sm:flex-row">
              <Link href={authed ? '/dashboard' : '/register'}>
                <Button size="lg" className="group w-full sm:w-auto">
                  {authed ? 'Open dashboard' : 'Create your account'}
                  <ArrowRight className="h-4 w-4 transition-transform group-hover:translate-x-0.5" />
                </Button>
              </Link>
              <code className="rounded-lg border border-border/70 bg-muted/50 px-4 py-2.5 font-mono text-xs text-muted-foreground">
                docker compose up -d
              </code>
            </div>
          </div>
        </Reveal>
      </section>

      {/* footer */}
      <footer className="border-t border-border/60">
        <div className="mx-auto flex max-w-6xl flex-col items-center justify-between gap-4 px-4 py-8 sm:flex-row sm:px-6">
          <div className="flex items-center gap-2">
            <div className="flex h-7 w-7 items-center justify-center rounded-md bg-primary text-primary-foreground">
              <MessageCircle className="h-4 w-4" />
            </div>
            <span className="text-sm font-medium">OpenMaytapi</span>
            <span className="text-xs text-muted-foreground">· Apache-2.0</span>
          </div>
          <div className="flex items-center gap-6 text-sm text-muted-foreground">
            <a href="#features" className="transition-colors hover:text-foreground">Features</a>
            <a href="#how" className="transition-colors hover:text-foreground">How it works</a>
            <Link href="/login" className="transition-colors hover:text-foreground">Sign in</Link>
          </div>
        </div>
      </footer>
    </div>
  );
}
