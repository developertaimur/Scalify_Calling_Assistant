"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { Header } from "@/components/layout/header";
import { LiveCallMonitorCard, useLiveCallMonitor } from "@/components/live-call-monitor";
import { Badge } from "@/components/ui/badge";
import { ButtonLink } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Alert, EmptyState } from "@/components/ui/alert";
import { apiFetch } from "@/lib/api/client";
import { usePollInterval } from "@/hooks/use-poll";
import { formatWhen } from "@/lib/utils";
import { callModeTone } from "@/lib/status";

type Metrics = {
  lead_count: number;
  dnc_count: number;
  active_calls: number;
  simulated_attempts: number;
  live_attempts: number;
  simulated_interested: number;
  live_interested: number;
  transfers_requested: number;
  transfers_connected: number;
  callback_requests: number;
  sms_scheduled?: number;
  sms_failed?: number;
  sms_sent_like?: number;
  cost: { status: string; note: string };
  active_campaigns: { id: number; name: string; status: string }[];
  recent_calls: {
    id: number;
    lead_name: string;
    mode: string;
    technical_status: string;
    interest_outcome: string;
    created_at: string;
  }[];
  handoffs_needing_attention: { id: number; customer_name: string; service_requested: string; created_at: string }[];
  upcoming_callbacks: { id: number; preferred_window: string; status: string; timezone_name?: string }[];
  configuration_issues: string[];
};

type Worker = { status: string; last_seen_at?: string | null; detail?: string };

function Stat({ label, value, hint }: { label: string; value: string | number; hint?: string }) {
  return (
    <div className="rounded-md border border-slate-100 bg-slate-50/80 px-3 py-3">
      <div className="text-xs text-slate-500">{label}</div>
      <div className="mt-1 text-2xl font-semibold tabular-nums text-slate-900">{value}</div>
      {hint ? <div className="mt-1 text-[11px] text-slate-500">{hint}</div> : null}
    </div>
  );
}

export default function OverviewPage() {
  const interval = usePollInterval(10000);
  const q = useQuery({
    queryKey: ["metrics"],
    queryFn: () => apiFetch<Metrics>("/metrics"),
    refetchInterval: interval,
    staleTime: 5000,
  });
  const worker = useQuery({
    queryKey: ["worker"],
    queryFn: () => apiFetch<Worker>("/ops/worker"),
    refetchInterval: 15000,
  });
  const live = useLiveCallMonitor();
  const m = q.data;

  return (
    <>
      <Header
        title="Overview"
        lastUpdated={q.dataUpdatedAt ? new Date(q.dataUpdatedAt) : null}
        stale={q.isError && !!q.data}
        action={
          <div className="flex flex-wrap gap-2">
            <ButtonLink href="/leads?import=1">Import leads</ButtonLink>
            <ButtonLink href="/campaigns?new=1" variant="secondary">
              Create campaign
            </ButtonLink>
            <ButtonLink href="/settings" variant="secondary">
              Review setup
            </ButtonLink>
          </div>
        }
      />
      <main className="space-y-4 p-4 sm:p-6">
        {q.isPending && !m ? <p className="text-sm text-slate-500">Loading metrics…</p> : null}
        {q.isError && !m ? (
          <Alert tone="danger" title="Could not load metrics">
            {q.error instanceof Error ? q.error.message : "Is the backend running?"}
          </Alert>
        ) : null}
        {m ? (
          <>
            {(m.configuration_issues?.length || 0) > 0 ? (
              <Alert tone="warn" title="Setup needs attention">
                <ul className="list-disc pl-4">
                  {m.configuration_issues.slice(0, 4).map((issue) => (
                    <li key={issue}>{issue}</li>
                  ))}
                </ul>
                <Link href="/settings" className="mt-2 inline-block font-medium text-teal-900 underline">
                  Open Settings
                </Link>
              </Alert>
            ) : null}

            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              <Stat label="Total leads" value={m.lead_count} />
              <Stat label="Active calls" value={m.active_calls} />
              <Stat label="Do-not-contact" value={m.dnc_count} />
              <Stat label="Callback requests" value={m.callback_requests} />
            </div>

            <LiveCallMonitorCard data={live.data} />

            <div className="grid gap-3 lg:grid-cols-2">
              <Card>
                <CardHeader title="Simulated activity" description="Never mixed into live totals" />
                <div className="grid grid-cols-2 gap-3 p-4">
                  <Stat label="Attempts" value={m.simulated_attempts} />
                  <Stat label="Interested" value={m.simulated_interested} />
                </div>
              </Card>
              <Card>
                <CardHeader title="Live activity" description="Real Retell attempts only" />
                <div className="grid grid-cols-2 gap-3 p-4">
                  <Stat label="Attempts" value={m.live_attempts} />
                  <Stat label="Interested" value={m.live_interested} />
                </div>
              </Card>
            </div>

            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              <Stat label="Transfers requested" value={m.transfers_requested} />
              <Stat label="Transfers connected" value={m.transfers_connected} hint="bridged/ended only" />
              <Stat
                label="SMS scheduled"
                value={m.sms_scheduled ?? 0}
                hint="Pending worker send"
              />
              <Stat
                label="SMS accepted / simulated"
                value={m.sms_sent_like ?? 0}
                hint={m.sms_failed ? `${m.sms_failed} failed` : "Delivered only after provider confirmation"}
              />
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <Card className="p-4 text-sm">
                <div className="text-xs font-medium uppercase tracking-wide text-slate-500">Worker health</div>
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <Badge
                    tone={
                      worker.data?.status === "ok" ? "ok" : worker.data?.status === "stale" ? "warn" : "neutral"
                    }
                  >
                    {worker.data?.status || (worker.isPending ? "checking…" : "unknown")}
                  </Badge>
                  {worker.data?.last_seen_at ? (
                    <span className="text-xs text-slate-500">Last seen {formatWhen(worker.data.last_seen_at)}</span>
                  ) : null}
                </div>
                <p className="mt-2 text-xs text-slate-500">
                  {worker.data?.detail || "Worker status comes from backend heartbeat checks."} Required for delayed
                  SMS and campaign dial jobs.
                </p>
              </Card>
              <Card className="p-4 text-sm">
                <div className="text-xs font-medium uppercase tracking-wide text-slate-500">Cost</div>
                <div className="mt-2 text-lg font-semibold text-slate-900">Unavailable</div>
                <p className="mt-1 text-xs text-slate-500">{m.cost.note}</p>
              </Card>
            </div>

            <div className="grid gap-4 lg:grid-cols-2">
              <Card>
                <CardHeader
                  title="Active campaigns"
                  action={
                    <ButtonLink href="/campaigns" variant="ghost">
                      All
                    </ButtonLink>
                  }
                />
                <ul className="divide-y divide-slate-100 p-2 text-sm">
                  {m.active_campaigns.length === 0 ? (
                    <li>
                      <EmptyState
                        title="No running or paused campaigns"
                        description="Create a campaign after importing leads."
                        action={
                          <ButtonLink href="/campaigns?new=1" variant="secondary">
                            Create campaign
                          </ButtonLink>
                        }
                      />
                    </li>
                  ) : (
                    m.active_campaigns.map((c) => (
                      <li key={c.id} className="flex items-center justify-between px-2 py-2">
                        <Link className="font-medium text-teal-800 hover:underline" href={`/campaigns/${c.id}`}>
                          {c.name}
                        </Link>
                        <Badge>{c.status}</Badge>
                      </li>
                    ))
                  )}
                </ul>
              </Card>
              <Card>
                <CardHeader
                  title="Handoffs needing attention"
                  action={
                    <ButtonLink href="/handoffs" variant="ghost">
                      Open
                    </ButtonLink>
                  }
                />
                <ul className="divide-y divide-slate-100 text-sm">
                  {m.handoffs_needing_attention.length === 0 ? (
                    <li className="px-4 py-8 text-center text-slate-500">Inbox clear.</li>
                  ) : (
                    m.handoffs_needing_attention.map((h) => (
                      <li key={h.id} className="px-4 py-2">
                        <div className="font-medium">{h.customer_name}</div>
                        <div className="text-xs text-slate-500">
                          {h.service_requested || "Service TBD"} · {formatWhen(h.created_at)}
                        </div>
                      </li>
                    ))
                  )}
                </ul>
              </Card>
              <Card>
                <CardHeader title="Recent calls" />
                <ul className="divide-y divide-slate-100 text-sm">
                  {m.recent_calls.length === 0 ? (
                    <li className="px-4 py-8 text-center text-slate-500">No calls yet.</li>
                  ) : (
                    m.recent_calls.map((c) => (
                      <li key={c.id} className="flex items-center justify-between gap-2 px-4 py-2">
                        <div>
                          <Link href={`/calls/${c.id}`} className="font-medium text-teal-800 hover:underline">
                            {c.lead_name || `Call #${c.id}`}
                          </Link>
                          <div className="text-xs text-slate-500">{formatWhen(c.created_at)}</div>
                        </div>
                        <div className="flex flex-wrap justify-end gap-1">
                          <Badge tone={callModeTone(c.mode)}>{c.mode}</Badge>
                          <Badge tone="info">{c.technical_status}</Badge>
                        </div>
                      </li>
                    ))
                  )}
                </ul>
              </Card>
              <Card>
                <CardHeader
                  title="Upcoming callback requests"
                  description="Preferences only — not booked meetings"
                />
                <ul className="divide-y divide-slate-100 text-sm">
                  {m.upcoming_callbacks.length === 0 ? (
                    <li className="px-4 py-8 text-center text-slate-500">No open callback requests.</li>
                  ) : (
                    m.upcoming_callbacks.map((c) => (
                      <li key={c.id} className="flex justify-between gap-2 px-4 py-2">
                        <span>{c.preferred_window}</span>
                        <Badge>{c.status}</Badge>
                      </li>
                    ))
                  )}
                </ul>
              </Card>
            </div>
          </>
        ) : null}
      </main>
    </>
  );
}
