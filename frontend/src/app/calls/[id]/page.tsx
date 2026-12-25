"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Header } from "@/components/layout/header";
import { LiveCallMonitorCard, useLiveCallMonitor } from "@/components/live-call-monitor";
import { Badge } from "@/components/ui/badge";
import { Button, ButtonLink } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Alert } from "@/components/ui/alert";
import { apiFetch } from "@/lib/api/client";
import { formatWhen } from "@/lib/utils";
import { callModeTone, smsStatusTone } from "@/lib/status";

type CallbackDetail = {
  id: number;
  preferred_window?: string;
  preferred_at?: string | null;
  timezone_name?: string | null;
  service_requested?: string;
  main_requirement?: string;
  conversation_summary?: string;
  status?: string;
  outcome_label?: string;
};

type Call = {
  id: number;
  lead_id?: number;
  lead_name?: string;
  lead_phone?: string;
  mode: string;
  technical_status: string;
  interest_outcome: string;
  business_outcome: string;
  transfer_status: string;
  transfer_destination: string;
  service_requested?: string;
  disconnection_reason?: string | null;
  voicemail_detected?: boolean;
  voicemail_left?: boolean;
  voicemail_text?: string;
  follow_up_sms_status?: string | null;
  follow_up_sms_scheduled_for?: string | null;
  follow_up_sms_id?: number | null;
  analysis_state?: string;
  transcript?: string | null;
  summary?: string | null;
  callback_preference?: string | null;
  callback_timezone?: string | null;
  error_detail?: string | null;
  created_at: string;
  duration_ms?: number | null;
  outcome_label?: string;
  summary_processing?: boolean;
  callback?: CallbackDetail | null;
};

export default function CallDetailPage() {
  const { id } = useParams<{ id: string }>();
  const qc = useQueryClient();
  const LIVE_STATUSES = new Set(["registered", "dispatching", "ongoing", "uncertain", "needs_review"]);
  const call = useQuery({
    queryKey: ["call", id],
    queryFn: () => apiFetch<Call>(`/calls/${id}`),
    refetchInterval: (q) => {
      const d = q.state.data;
      if (!d) return false;
      if (d.mode === "live" && LIVE_STATUSES.has(d.technical_status)) return 3000;
      if (d.analysis_state === "pending") return 8000;
      return false;
    },
  });
  const live = useLiveCallMonitor(!!call.data && call.data.mode === "live" && LIVE_STATUSES.has(call.data.technical_status));
  const refresh = useMutation({
    mutationFn: () => apiFetch(`/calls/${id}/refresh`, { method: "POST" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["call", id] });
      qc.invalidateQueries({ queryKey: ["live-call"] });
    },
  });
  const reconcile = useMutation({
    mutationFn: () => apiFetch(`/calls/${id}/reconcile`, { method: "POST" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["call", id] });
      qc.invalidateQueries({ queryKey: ["live-call"] });
    },
  });
  const c = call.data;
  const viewerTz = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const cb = c?.callback;
  const showLivePanel =
    !!c && c.mode === "live" && LIVE_STATUSES.has(c.technical_status) && live.data?.call?.id === Number(id);

  return (
    <>
      <Header
        title={`Call #${id}`}
        action={
          <div className="flex gap-2">
            <Button variant="secondary" onClick={() => refresh.mutate()} disabled={refresh.isPending}>
              Refresh status
            </Button>
            <Button variant="secondary" onClick={() => reconcile.mutate()} disabled={reconcile.isPending}>
              Reconcile
            </Button>
          </div>
        }
      />
      <main className="space-y-4 p-4 sm:p-6">
        {call.isError ? <Alert tone="danger">Could not load this call.</Alert> : null}
        {c ? (
          <>
            {showLivePanel ? <LiveCallMonitorCard data={live.data} /> : null}
            <Card className="grid gap-3 p-4 text-sm sm:grid-cols-2">
              <div className="sm:col-span-2">
                Outcome:{" "}
                <Badge tone={c.interest_outcome === "callback_requested" ? "ok" : "neutral"}>
                  {c.outcome_label || c.interest_outcome}
                </Badge>
              </div>
              <div>
                Customer: <span className="font-medium">{c.lead_name || "—"}</span>
              </div>
              <div className="font-mono text-xs">{c.lead_phone || "—"}</div>
              <div>
                Mode <Badge className="ml-2" tone={callModeTone(c.mode)}>{c.mode}</Badge>
              </div>
              <div>Technical: {c.technical_status}</div>
              <div>Interest: {c.interest_outcome}</div>
              <div>Business: {c.business_outcome}</div>
              <div>
                Transfer: {c.transfer_status}
                {c.transfer_destination ? ` → ${c.transfer_destination}` : ""}
              </div>
              <div>Service: {(c.service_requested || "—").replaceAll("_", " ")}</div>
              <div>Created: {formatWhen(c.created_at)}</div>
              <div>Duration: {c.duration_ms != null ? `${Math.round(c.duration_ms / 1000)}s` : "—"}</div>
              <div>Disconnect: {c.disconnection_reason || "—"}</div>
              <div>
                Analysis:{" "}
                {c.analysis_state === "pending" ? (
                  <Badge tone="warn">Analysis pending</Badge>
                ) : (
                  c.analysis_state || "—"
                )}
              </div>
              <div>
                Voicemail detected:{" "}
                <Badge tone={c.voicemail_detected ? "warn" : "neutral"}>{c.voicemail_detected ? "yes" : "no"}</Badge>
              </div>
              <div>
                Voicemail left:{" "}
                <Badge tone={c.voicemail_left ? "ok" : "neutral"}>{c.voicemail_left ? "yes" : "no"}</Badge>
              </div>
              <div className="sm:col-span-2">
                SMS follow-up:{" "}
                {c.follow_up_sms_status ? (
                  <>
                    <Badge tone={smsStatusTone(c.follow_up_sms_status)}>{c.follow_up_sms_status}</Badge>
                    {c.follow_up_sms_scheduled_for ? ` · run ${formatWhen(c.follow_up_sms_scheduled_for)}` : ""}
                    {c.follow_up_sms_id != null ? (
                      <>
                        {" · "}
                        <Link className="text-teal-800 underline" href={`/sms#sms-${c.follow_up_sms_id}`}>
                          SMS #{c.follow_up_sms_id}
                        </Link>
                      </>
                    ) : null}
                  </>
                ) : (
                  "none"
                )}
              </div>
              {c.lead_id ? (
                <div>
                  Lead:{" "}
                  <Link className="text-teal-800 underline" href="/leads">
                    #{c.lead_id}
                  </Link>
                </div>
              ) : null}
              {c.voicemail_text ? (
                <div className="sm:col-span-2 rounded-md border border-slate-100 bg-slate-50 p-3 text-xs text-slate-700">
                  <div className="font-medium text-slate-800">Prepared voicemail text</div>
                  <p className="mt-1 whitespace-pre-wrap">{c.voicemail_text}</p>
                </div>
              ) : null}
              {c.callback_preference && !cb ? (
                <div className="sm:col-span-2">
                  Callback preference (not a booking): {c.callback_preference} ({c.callback_timezone || "tz unknown"})
                </div>
              ) : null}
              {c.error_detail ? <Alert tone="danger" className="sm:col-span-2">{c.error_detail}</Alert> : null}
            </Card>
            {cb ? (
              <Card>
                <CardHeader
                  title="Interested — callback requested"
                  description="Saved for the sales team. Not a confirmed calendar appointment."
                />
                <div className="grid gap-2 p-4 text-sm sm:grid-cols-2">
                  <div>Requested service: {(cb.service_requested || c.service_requested || "—").replaceAll("_", " ")}</div>
                  <div>Status: {cb.status}</div>
                  <div className="sm:col-span-2">Main requirement: {cb.main_requirement || "—"}</div>
                  <div className="sm:col-span-2">Window: {cb.preferred_window}</div>
                  {cb.preferred_at ? (
                    <>
                      <div>
                        Customer-local: {formatWhen(cb.preferred_at, cb.timezone_name || undefined)}
                        {cb.timezone_name ? ` (${cb.timezone_name})` : ""}
                      </div>
                      <div>
                        Operator-local ({viewerTz}): {formatWhen(cb.preferred_at, viewerTz)}
                      </div>
                    </>
                  ) : (
                    <div className="sm:col-span-2 text-slate-500">Exact datetime not stored — see window text.</div>
                  )}
                  <div className="sm:col-span-2">
                    <Link className="text-teal-800 underline" href="/callbacks">
                      Open callbacks board
                    </Link>
                  </div>
                </div>
              </Card>
            ) : null}
            <Card>
              <CardHeader title="Summary" />
              <p className="p-4 text-sm text-slate-700">
                {c.summary_processing || (c.analysis_state === "pending" && !c.summary)
                  ? "Summary processing — results will appear when available."
                  : cb?.conversation_summary || c.summary || "No summary available."}
              </p>
            </Card>
            <Card>
              <CardHeader title="Transcript" description="Shown only when stored" />
              {c.transcript ? (
                <pre className="max-h-96 overflow-auto whitespace-pre-wrap p-4 text-xs text-slate-800">{c.transcript}</pre>
              ) : (
                <p className="p-4 text-sm text-slate-500">
                  {c.analysis_state === "pending" ? "Analysis pending — no transcript yet." : "No transcript on this record."}
                </p>
              )}
            </Card>
            <Card>
              <CardHeader title="Handoff / transfer" description="Sales answers transferred calls in Zoom Phone" />
              <div className="space-y-2 p-4 text-sm text-slate-700">
                <div>Transfer status: {c.transfer_status}</div>
                <div>Destination: {c.transfer_destination || "—"}</div>
                <p className="text-xs text-slate-500">
                  There is no browser “Answer call” button. Review handoffs in Human Handoffs if a specialist summary
                  was saved.
                </p>
                <ButtonLink href="/handoffs" variant="secondary">
                  Open handoffs
                </ButtonLink>
              </div>
            </Card>
          </>
        ) : (
          <p className="text-sm text-slate-500">Loading…</p>
        )}
      </main>
    </>
  );
}
