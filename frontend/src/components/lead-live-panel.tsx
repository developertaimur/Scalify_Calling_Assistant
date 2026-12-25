"use client";

import { useEffect, useRef, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Alert } from "@/components/ui/alert";
import { ButtonLink } from "@/components/ui/button";
import { apiFetch } from "@/lib/api/client";
import { formatWhen } from "@/lib/utils";

type LeadLiveSnapshot = {
  lead: {
    id: number;
    name: string;
    phone_e164: string;
    service_needed: string;
    company?: string;
  };
  live_status: string;
  elapsed_seconds: number | null;
  event_seq?: number;
  call: null | {
    id: number;
    technical_status: string;
    interest_outcome?: string;
    callback_preference?: string | null;
    transfer_status?: string;
    analysis_state?: string;
    retell_agent_version?: string;
    dispatched_at?: string | null;
    started_at?: string | null;
    ended_at?: string | null;
    duration_ms?: number | null;
    error_detail?: string | null;
  };
  transcript: string;
  transcript_turns: { speaker: string; text: string }[];
  live_transcript_available: boolean;
  live_transcript_note?: string | null;
  provisional_summary: string;
  provisional_label?: string | null;
  final_summary: string;
  transfer: null | {
    status: string;
    destination_masked: string;
    failure_reason: string;
    whisper_summary: string;
    handoff_saved?: boolean;
    transfer_connected?: boolean;
    successful: boolean;
    tools: { tool_name: string; status: string; created_at?: string | null }[];
  };
};

function statusTone(status: string): "ok" | "warn" | "info" | "neutral" | "danger" {
  if (status === "Connected" || status === "Transferring") return "ok";
  if (status === "Dialing" || status === "Queued") return "warn";
  if (status === "Failed") return "danger";
  if (status === "Ended") return "info";
  return "neutral";
}

function formatElapsed(sec: number | null): string {
  if (sec == null) return "—";
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  if (h > 0) return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  return `${m}:${String(s).padStart(2, "0")}`;
}

function msOf(iso: string | null | undefined): number | null {
  if (!iso) return null;
  const n = Date.parse(iso);
  return Number.isNaN(n) ? null : n;
}

/** Live status, provisional/final summary, and transcript for the selected lead. */
export function LeadLivePanel({ leadId }: { leadId: number }) {
  const [data, setData] = useState<LeadLiveSnapshot | null>(null);
  const [error, setError] = useState("");
  const [streamState, setStreamState] = useState<"connecting" | "live" | "idle" | "error">("connecting");
  const [tick, setTick] = useState(0);
  const esRef = useRef<EventSource | null>(null);
  const lastSeqRef = useRef(0);
  // Local talk-clock start when we first see Connected for this attempt (conversation clock).
  const talkStartRef = useRef<{ callId: number; atMs: number } | null>(null);
  const frozenTalkRef = useRef<{ callId: number; seconds: number } | null>(null);

  // Start / freeze talk clock from status changes (not during render).
  useEffect(() => {
    const call = data?.call;
    const status = data?.live_status;
    if (!call?.id || !status) return;
    const talking = status === "Connected" || status === "Transferring";
    const ended = status === "Ended" || Boolean(call.ended_at);
    if (talking) {
      if (!talkStartRef.current || talkStartRef.current.callId !== call.id) {
        talkStartRef.current = { callId: call.id, atMs: Date.now() };
        frozenTalkRef.current = null;
      }
      return;
    }
    if (ended && talkStartRef.current?.callId === call.id && !frozenTalkRef.current) {
      const endMs = msOf(call.ended_at) ?? Date.now();
      frozenTalkRef.current = {
        callId: call.id,
        seconds: Math.max(0, Math.floor((endMs - talkStartRef.current.atMs) / 1000)),
      };
      setTick((n) => n + 1);
    }
  }, [data?.live_status, data?.call?.id, data?.call?.ended_at]);

  // Tick only while conversation is live — stop when the call ends.
  useEffect(() => {
    const status = data?.live_status;
    const talking = status === "Connected" || status === "Transferring";
    if (!talking) return;
    const id = window.setInterval(() => setTick((n) => n + 1), 1000);
    return () => window.clearInterval(id);
  }, [data?.live_status, data?.call?.id]);

  useEffect(() => {
    let cancelled = false;
    setData(null);
    setError("");
    setStreamState("connecting");
    lastSeqRef.current = 0;
    talkStartRef.current = null;
    frozenTalkRef.current = null;

    const applySnap = (snap: LeadLiveSnapshot) => {
      const seq = Number(snap.event_seq || 0);
      if (seq && seq < lastSeqRef.current) return;
      if (seq) lastSeqRef.current = seq;
      setData(snap);
      setStreamState(snap.live_status === "Idle" ? "idle" : "live");
    };

    apiFetch<LeadLiveSnapshot>(`/leads/${leadId}/live`)
      .then((snap) => {
        if (!cancelled) applySnap(snap);
      })
      .catch((e: Error) => {
        if (!cancelled) setError(e.message);
      });

    const es = new EventSource(`/api/proxy/leads/${leadId}/live/stream`);
    esRef.current = es;

    es.addEventListener("hello", () => {
      if (!cancelled) setStreamState("live");
    });
    es.addEventListener("lead_live", (ev) => {
      try {
        const snap = JSON.parse((ev as MessageEvent).data) as LeadLiveSnapshot;
        if (!cancelled) applySnap(snap);
      } catch {
        /* ignore malformed */
      }
    });
    es.addEventListener("stream_end", () => {
      if (!cancelled) setStreamState("idle");
      es.close();
    });
    es.addEventListener("error", () => {
      if (!cancelled && es.readyState === EventSource.CLOSED) setStreamState("error");
    });

    const poll = window.setInterval(() => {
      apiFetch<LeadLiveSnapshot>(`/leads/${leadId}/live`)
        .then((snap) => {
          if (!cancelled) applySnap(snap);
        })
        .catch(() => undefined);
    }, 4000);

    return () => {
      cancelled = true;
      es.close();
      esRef.current = null;
      window.clearInterval(poll);
    };
  }, [leadId]);

  if (error && !data) {
    const soft =
      /not found/i.test(error)
        ? "Live call status endpoint is unavailable. Restart the API (python -m scalify_calling) if this persists after an update."
        : error;
    return <Alert tone="warn">{soft}</Alert>;
  }
  if (!data) {
    return <p className="text-xs text-slate-500">Loading call status and summary…</p>;
  }

  const call = data.call;
  const transfer = data.transfer;
  const conversationSummary = data.final_summary || data.provisional_summary || "";
  const summaryIsProvisional = Boolean(data.provisional_summary && !data.final_summary);
  const status = data.live_status;
  const inConversation = status === "Connected" || status === "Transferring";
  const dialing = status === "Queued" || status === "Dialing";
  const callEnded = status === "Ended" || Boolean(call?.ended_at);

  void tick; // re-render each second while Connected/Transferring
  let callTimeSeconds: number | null = null;
  let callTimeLabel = "Call time";
  if (inConversation && talkStartRef.current?.callId === call?.id) {
    callTimeLabel = "Call time";
    callTimeSeconds = Math.max(0, Math.floor((Date.now() - talkStartRef.current.atMs) / 1000));
  } else if (callEnded && frozenTalkRef.current?.callId === call?.id) {
    callTimeLabel = "Call time (ended)";
    callTimeSeconds = frozenTalkRef.current.seconds;
  } else if (callEnded && call?.duration_ms != null && call.duration_ms >= 0) {
    callTimeLabel = "Call time (ended)";
    callTimeSeconds = Math.floor(call.duration_ms / 1000);
  } else if (callEnded) {
    const start = msOf(call?.started_at);
    const end = msOf(call?.ended_at);
    callTimeLabel = "Call time (ended)";
    callTimeSeconds = start != null && end != null ? Math.max(0, Math.floor((end - start) / 1000)) : null;
  } else if (dialing) {
    callTimeLabel = "Dialing";
    const start = msOf(call?.dispatched_at);
    callTimeSeconds = start != null ? Math.max(0, Math.floor((Date.now() - start) / 1000)) : null;
  }

  return (
    <div className="space-y-3 border-t border-slate-100 pt-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs font-semibold uppercase tracking-wide text-slate-600">Call</span>
          <Badge tone={statusTone(data.live_status)}>{data.live_status}</Badge>
          {streamState === "live" ? <Badge tone="ok">live</Badge> : null}
          {call?.retell_agent_version ? <Badge tone="neutral">agent v{call.retell_agent_version}</Badge> : null}
        </div>
        {call ? (
          <ButtonLink href={`/calls/${call.id}`} variant="secondary">
            Call #{call.id}
          </ButtonLink>
        ) : null}
      </div>

      <div
        className={
          inConversation
            ? "rounded-md border border-teal-200 bg-teal-50/80 px-3 py-2"
            : "rounded-md border border-slate-200 bg-slate-50 px-3 py-2"
        }
      >
        <div className="flex flex-wrap items-end justify-between gap-2">
          <div>
            <div className="text-xs font-semibold uppercase tracking-wide text-slate-600">{callTimeLabel}</div>
            <div className="mt-0.5 font-mono text-2xl font-semibold tabular-nums text-slate-900">
              {formatElapsed(callTimeSeconds)}
            </div>
          </div>
          <div className="text-right text-xs text-slate-600">
            {inConversation ? <div>Conversation in progress…</div> : null}
            {dialing ? <div>Waiting for customer to pick up…</div> : null}
            {callEnded && call?.ended_at ? <div>Ended {formatWhen(call.ended_at)}</div> : null}
            {!inConversation && !dialing && !callEnded ? <div>No active conversation timer</div> : null}
          </div>
        </div>
      </div>

      <div className="grid gap-2 sm:grid-cols-3">
        <div>
          <div className="text-xs text-slate-500">Interest</div>
          <div>{call?.interest_outcome || "—"}</div>
        </div>
        <div>
          <div className="text-xs text-slate-500">Callback request</div>
          <div>{call?.callback_preference || "—"}</div>
        </div>
        <div>
          <div className="text-xs text-slate-500">Transfer</div>
          <div>
            {transfer?.status || "not_requested"}
            {transfer?.destination_masked ? ` → ${transfer.destination_masked}` : ""}
          </div>
        </div>
      </div>

      <div className="flex flex-wrap gap-2">
        {transfer?.handoff_saved ? (
          <Badge tone="info">Handoff saved</Badge>
        ) : (
          <Badge tone="neutral">Handoff not saved</Badge>
        )}
        {transfer?.transfer_connected || transfer?.successful ? (
          <Badge tone="ok">Transfer connected</Badge>
        ) : (
          <Badge tone="neutral">Transfer not connected</Badge>
        )}
      </div>
      {transfer?.handoff_saved && !transfer?.transfer_connected && !transfer?.successful ? (
        <Alert tone="info">
          Handoff is saved. Waiting for Retell transfer_call to bridge — this is not a connected transfer yet.
        </Alert>
      ) : null}
      {transfer?.failure_reason ? (
        <Alert tone="danger" title="Transfer failure">
          {transfer.failure_reason}
        </Alert>
      ) : null}
      {transfer?.transfer_connected || transfer?.successful ? (
        <Alert tone="ok">Transfer connected to specialist.</Alert>
      ) : null}
      {call?.error_detail ? (
        <Alert tone="danger" title="Call error">
          {call.error_detail}
        </Alert>
      ) : null}

      <div
        className={
          summaryIsProvisional
            ? "rounded-md border border-amber-200 bg-amber-50/70 p-3"
            : "rounded-md border border-slate-200 bg-slate-50 p-3"
        }
      >
        <div
          className={
            summaryIsProvisional
              ? "text-xs font-semibold uppercase tracking-wide text-amber-900"
              : "text-xs font-semibold uppercase tracking-wide text-slate-700"
          }
        >
          {data.final_summary
            ? "Conversation summary"
            : data.provisional_summary
              ? data.provisional_label || "Live — provisional."
              : "Conversation summary"}
        </div>
        {conversationSummary ? (
          <p className="mt-1 text-sm text-slate-800 whitespace-pre-wrap">{conversationSummary}</p>
        ) : (
          <p className="mt-1 text-xs text-slate-500">
            {data.live_status === "Idle"
              ? "No call yet for this lead. Summary appears during or after a call."
              : data.live_transcript_note ||
                "Summary will appear when transcript content is available, or after post-call analysis."}
          </p>
        )}
        {call?.ended_at && data.final_summary ? (
          <p className="mt-1 text-xs text-slate-500">Ended {formatWhen(call.ended_at)}</p>
        ) : null}
      </div>

      <div>
        <div className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-600">Transcript</div>
        {data.live_transcript_available ? (
          <div className="max-h-48 space-y-1 overflow-y-auto rounded-md border border-slate-100 bg-white p-2 text-xs">
            {data.transcript_turns.length
              ? data.transcript_turns.map((t, i) => (
                  <div key={`${t.speaker}-${i}`}>
                    <span className="font-semibold">{t.speaker}: </span>
                    {t.text}
                  </div>
                ))
              : data.transcript.split("\n").map((line, i) => <div key={i}>{line}</div>)}
          </div>
        ) : (
          <p className="text-xs text-slate-500">{data.live_transcript_note}</p>
        )}
      </div>
    </div>
  );
}
