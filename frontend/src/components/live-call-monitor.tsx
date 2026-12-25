"use client";

import { useQuery } from "@tanstack/react-query";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { ButtonLink } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { apiFetch } from "@/lib/api/client";
import { formatWhen } from "@/lib/utils";

type LiveSignal = {
  code: string;
  label: string;
  tone: "ok" | "warn" | "info" | "neutral" | "danger";
  hint: string;
};

type SalesQueueItem = {
  kind: string;
  lead_id: number;
  lead_name: string;
  lead_phone: string;
  service_requested?: string;
  preferred_window?: string;
  preferred_at?: string | null;
  timezone_name?: string | null;
  needs_time?: boolean;
  call_attempt_id?: number | null;
  status?: string;
  signal_label?: string;
  summary?: string;
};

export type LiveCallMonitor = {
  active: boolean;
  phase: string;
  phase_label: string;
  connection_label?: string;
  note?: string;
  script_visible: boolean;
  signal?: LiveSignal;
  sales_queue?: SalesQueueItem[];
  call: null | {
    id: number;
    lead_id?: number;
    lead_name: string;
    lead_company?: string;
    lead_email?: string;
    lead_timezone?: string | null;
    lead_notes?: string;
    to_number: string;
    from_number: string;
    service_label: string;
    technical_status: string;
    interest_outcome?: string;
    prompt_version_label?: string;
    transfer_status?: string;
    dispatched_at?: string | null;
    started_at?: string | null;
    callback_preference?: string | null;
    callback_timezone?: string | null;
    callback?: {
      id: number;
      preferred_window?: string;
      preferred_at?: string | null;
      timezone_name?: string | null;
      needs_time?: boolean;
    } | null;
    transcript?: string;
    transcript_turns?: { speaker: string; text: string; timestamp?: string; timing_available?: boolean }[];
    summary?: string;
  };
  script: {
    source: string;
    version_label: string;
    begin_message: string;
    opening_greeting: string;
    main_pitch: string;
    service_questions: Record<string, string>;
    objection_responses: string;
    interested_guidance: string;
    busy_guidance: string;
    callback_guidance: string;
    transfer_guidance: string;
  };
};

function phaseTone(phase: string): "ok" | "warn" | "info" | "neutral" {
  if (phase === "connected") return "ok";
  if (phase === "dialing") return "warn";
  if (phase === "reconciling") return "info";
  return "neutral";
}

function signalTone(tone?: string): "ok" | "warn" | "info" | "neutral" | "danger" {
  if (tone === "ok" || tone === "warn" || tone === "info" || tone === "danger") return tone;
  return "neutral";
}

export function useLiveCallMonitor(enabled = true) {
  return useQuery({
    queryKey: ["live-call"],
    queryFn: async () => {
      // Only ask Retell to refresh while a call is active. Idle refresh was stalling
      // the single API worker and causing 12s frontend timeouts on Leads.
      const first = await apiFetch<LiveCallMonitor>("/ops/live-call");
      if (!first.active) return first;
      return apiFetch<LiveCallMonitor>("/ops/live-call?refresh=true");
    },
    enabled,
    refetchInterval: (q) => (q.state.data?.active ? 3000 : 12000),
    staleTime: 2000,
  });
}

export function LiveCallMonitorCard({
  data,
  compact = false,
}: {
  data: LiveCallMonitor | undefined;
  compact?: boolean;
}) {
  if (!data) {
    return (
      <Card>
        <CardHeader title="Live calling" description="Loading…" />
        <p className="p-4 text-sm text-slate-500">Checking for an active Retell call…</p>
      </Card>
    );
  }

  const signal = data.signal;
  const queue = data.sales_queue || [];
  const script = data.script;

  if (!data.active || !data.call) {
    return (
      <div className="space-y-4">
        <Card>
          <CardHeader
            title="Live calling"
            description="No active outbound call"
            action={
              <ButtonLink href="/leads" variant="secondary">
                Place a live call
              </ButtonLink>
            }
          />
          <div className="space-y-3 p-4">
            <Badge tone="neutral">Idle</Badge>
            <p className="text-sm text-slate-600">
              {data.note ||
                "Live calling appears here only while a Retell outbound call is ringing or connected."}
            </p>
            <p className="text-xs text-slate-500">
              Start from <strong>Leads → Call this lead</strong> (allowlisted numbers only). This panel
              refreshes every few seconds.
            </p>
          </div>
        </Card>
        <SalesFollowUpQueue items={queue} />
      </div>
    );
  }

  const call = data.call;
  const connected = data.phase === "connected";

  return (
    <div className="space-y-4">
      <Card className={connected ? "border-teal-300 ring-1 ring-teal-200" : undefined}>
        <CardHeader
          title="Live calling"
          description={data.connection_label || data.phase_label}
          action={
            <div className="flex flex-wrap gap-2">
              {call.lead_id ? (
                <ButtonLink href="/leads" variant="secondary">
                  Lead #{call.lead_id}
                </ButtonLink>
              ) : null}
              <ButtonLink href={`/calls/${call.id}`} variant="secondary">
                Open call #{call.id}
              </ButtonLink>
              <ButtonLink href="/callbacks">Callbacks board</ButtonLink>
            </div>
          }
        />
        <div className="space-y-4 p-4">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={phaseTone(data.phase)}>{data.connection_label || data.phase_label}</Badge>
            {signal ? <Badge tone={signalTone(signal.tone)}>{signal.label}</Badge> : null}
            <Badge tone="info">{call.technical_status}</Badge>
            {call.interest_outcome && call.interest_outcome !== "pending" ? (
              <Badge tone="neutral">outcome: {call.interest_outcome}</Badge>
            ) : null}
            {call.transfer_status && call.transfer_status !== "not_requested" ? (
              <Badge>transfer: {call.transfer_status}</Badge>
            ) : null}
          </div>

          <div className="rounded-md border border-teal-100 bg-teal-50/60 p-3">
            <div className="text-xs font-semibold uppercase tracking-wide text-teal-900">
              Real customer for sales
            </div>
            <div className="mt-2 grid gap-2 text-sm sm:grid-cols-2">
              <div>
                <div className="text-xs text-slate-500">Name</div>
                <div className="font-semibold text-slate-900">{call.lead_name || "—"}</div>
              </div>
              <div>
                <div className="text-xs text-slate-500">Phone (call back)</div>
                <div className="font-mono text-sm font-semibold text-slate-900">{call.to_number}</div>
              </div>
              <div>
                <div className="text-xs text-slate-500">Company</div>
                <div className="text-slate-800">{call.lead_company || "—"}</div>
              </div>
              <div>
                <div className="text-xs text-slate-500">Service</div>
                <div className="font-medium text-slate-900">{call.service_label}</div>
              </div>
              <div>
                <div className="text-xs text-slate-500">Customer timezone</div>
                <div className="text-slate-800">{call.lead_timezone || call.callback_timezone || "—"}</div>
              </div>
              <div>
                <div className="text-xs text-slate-500">Started</div>
                <div className="text-slate-800">{formatWhen(call.started_at || call.dispatched_at)}</div>
              </div>
              {call.lead_email ? (
                <div className="sm:col-span-2">
                  <div className="text-xs text-slate-500">Email</div>
                  <div className="text-slate-800">{call.lead_email}</div>
                </div>
              ) : null}
              {call.callback?.preferred_window || call.callback_preference ? (
                <div className="sm:col-span-2">
                  <div className="text-xs text-slate-500">Callback window</div>
                  <div className="font-medium text-slate-900">
                    {call.callback?.preferred_window || call.callback_preference}
                  </div>
                  {call.callback?.preferred_at ? (
                    <div className="text-xs text-slate-600">
                      Exact: {formatWhen(call.callback.preferred_at, call.callback.timezone_name || undefined)}
                    </div>
                  ) : (
                    <div className="text-xs text-amber-800">Exact day/time not confirmed yet</div>
                  )}
                </div>
              ) : null}
              {call.lead_notes ? (
                <div className="sm:col-span-2">
                  <div className="text-xs text-slate-500">Lead notes</div>
                  <p className="text-sm text-slate-700">{call.lead_notes}</p>
                </div>
              ) : null}
            </div>
          </div>

          <Alert tone={connected ? "ok" : "info"}>{data.note || signal?.hint}</Alert>

          {data.script_visible ? (
            <div className="space-y-3 rounded-md border border-slate-200 bg-slate-50/80 p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-sm font-semibold text-slate-900">Live call script</h3>
                <Badge tone="neutral">
                  {script.source} · {script.version_label}
                </Badge>
              </div>
              <ScriptBlock label="Opening / begin message" body={script.begin_message || script.opening_greeting} />
              <ScriptBlock label="Main pitch" body={script.main_pitch} />
              {!compact ? (
                <>
                  <ScriptBlock label="If interested / warm" body={script.interested_guidance} />
                  <ScriptBlock label="If busy" body={script.busy_guidance} />
                  <ScriptBlock label="Callback (save for sales)" body={script.callback_guidance} />
                  <ScriptBlock label="Transfer" body={script.transfer_guidance} />
                  <ScriptBlock label="Objections" body={script.objection_responses} />
                </>
              ) : null}
            </div>
          ) : null}

          <div className="space-y-2">
            <h3 className="text-sm font-semibold text-slate-900">Live transcript</h3>
            {call.transcript_turns?.length ? (
              <div className="max-h-64 space-y-2 overflow-auto rounded-md border border-slate-100 bg-white p-3">
                {call.transcript_turns.map((t, idx) => (
                  <div key={idx} className="text-sm">
                    <div className="text-[11px] font-semibold uppercase text-slate-500">{t.speaker}</div>
                    <div className="text-slate-800">{t.text}</div>
                  </div>
                ))}
              </div>
            ) : call.transcript ? (
              <pre className="max-h-64 overflow-auto whitespace-pre-wrap rounded-md border border-slate-100 bg-white p-3 text-xs">
                {call.transcript}
              </pre>
            ) : (
              <p className="text-sm text-slate-500">
                Transcript appears as Retell provides lines. Interest badges update from customer lines.
              </p>
            )}
          </div>
        </div>
      </Card>

      <SalesFollowUpQueue items={queue} />
    </div>
  );
}

function SalesFollowUpQueue({ items }: { items: SalesQueueItem[] }) {
  return (
    <Card>
      <CardHeader
        title="Sales follow-up queue"
        description="Real customers to call back — not simulated"
        action={
          <ButtonLink href="/callbacks" variant="secondary">
            Open callbacks
          </ButtonLink>
        }
      />
      {items.length === 0 ? (
        <p className="p-4 text-sm text-slate-500">
          No warm or callback customers waiting. Interested / callback-requested live leads appear here.
        </p>
      ) : (
        <ul className="divide-y divide-slate-100 text-sm">
          {items.map((item) => (
            <li key={`${item.kind}-${item.lead_id}-${item.call_attempt_id || 0}`} className="space-y-1 px-4 py-3">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <div className="font-medium text-slate-900">
                    {item.lead_name || `Lead #${item.lead_id}`}
                    <span className="ml-2 font-mono text-xs font-normal text-slate-700">{item.lead_phone}</span>
                  </div>
                  <div className="mt-1 flex flex-wrap gap-1">
                    <Badge tone="ok">{item.signal_label || "Follow up"}</Badge>
                    {item.needs_time ? <Badge tone="warn">Needs day/time</Badge> : null}
                  </div>
                  <div className="mt-1 text-xs text-slate-600">
                    {(item.service_requested || "—").replaceAll("_", " ")}
                    {item.preferred_window ? ` · ${item.preferred_window}` : ""}
                    {item.timezone_name ? ` · ${item.timezone_name}` : ""}
                  </div>
                  {item.summary ? <p className="mt-1 line-clamp-2 text-xs text-slate-600">{item.summary}</p> : null}
                </div>
                <div className="flex flex-wrap gap-2">
                  {item.call_attempt_id ? (
                    <ButtonLink href={`/calls/${item.call_attempt_id}`} variant="secondary">
                      Call #{item.call_attempt_id}
                    </ButtonLink>
                  ) : null}
                  <ButtonLink href="/callbacks" variant="secondary">
                    Board
                  </ButtonLink>
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function ScriptBlock({ label, body }: { label: string; body: string }) {
  if (!body?.trim()) return null;
  return (
    <div>
      <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">{label}</div>
      <p className="mt-1 whitespace-pre-wrap text-sm text-slate-800">{body}</p>
    </div>
  );
}
