"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Header } from "@/components/layout/header";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Field, Select, TextArea } from "@/components/ui/input";
import { apiFetch } from "@/lib/api/client";
import { formatWhen } from "@/lib/utils";

type Suggestion = {
  id: number;
  category: string;
  evidence_quote: string;
  evidence_timestamp: string;
  timing_available: boolean;
  improvement: string;
  suggested_replacement: string;
  edited_replacement: string;
  explanation: string;
  knowledge_section: string;
  status: string;
  conflict_flag: boolean;
  conflict_detail: string;
};

type Detail = {
  id: number;
  customer_name: string;
  service: string;
  outcome: string;
  summary?: string | null;
  transcript?: string | null;
  transcript_turns: { speaker: string; text: string; timestamp?: string; timing_available?: boolean }[];
  recording_url: string;
  recording_available: boolean;
  callback?: Record<string, unknown> | null;
  handoff?: Record<string, unknown> | null;
  prompt_version_label: string;
  review_status: string;
  analysis_configured: boolean;
  jobs: { id: number; status: string; error_safe?: string }[];
  suggestions: Suggestion[];
  is_demo?: boolean;
  feature_label: string;
  created_at?: string | null;
};

export default function CallReviewDetailPage() {
  const { id } = useParams<{ id: string }>();
  const qc = useQueryClient();
  const detail = useQuery({
    queryKey: ["call-review", id],
    queryFn: () => apiFetch<Detail>(`/call-review/${id}`),
    refetchInterval: (q) => {
      const jobs = q.state.data?.jobs || [];
      return jobs.some((j) => j.status === "queued" || j.status === "running") ? 4000 : false;
    },
  });
  const [edits, setEdits] = useState<Record<number, string>>({});
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  useEffect(() => {
    if (!detail.data) return;
    const next: Record<number, string> = {};
    for (const s of detail.data.suggestions) {
      next[s.id] = s.edited_replacement || s.suggested_replacement;
    }
    setEdits(next);
  }, [detail.data]);

  const analyze = useMutation({
    mutationFn: () => apiFetch<{ ok: boolean; error?: string; duplicate?: boolean }>(`/call-review/${id}/analyze`, { method: "POST", body: "{}" }),
    onSuccess: async (data) => {
      await qc.invalidateQueries({ queryKey: ["call-review", id] });
      if (data.duplicate) setErr("Analysis already in progress.");
      else if (!data.ok) setErr(data.error || "Analysis could not start.");
      else {
        setMsg("Analysis queued.");
        setErr("");
      }
    },
    onError: (e: Error) => setErr(e.message),
  });
  const patchReview = useMutation({
    mutationFn: (review_status: string) =>
      apiFetch(`/call-review/${id}`, { method: "PATCH", body: JSON.stringify({ review_status }) }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["call-review", id] }),
  });
  const patchSuggestion = useMutation({
    mutationFn: ({ suggestionId, status, edited }: { suggestionId: number; status: string; edited?: string }) =>
      apiFetch(`/call-review/suggestions/${suggestionId}`, {
        method: "PATCH",
        body: JSON.stringify({ status, edited_replacement: edited }),
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["call-review", id] }),
    onError: (e: Error) => setErr(e.message),
  });
  const applySuggestion = useMutation({
    mutationFn: (suggestionId: number) =>
      apiFetch<{ note?: string }>(`/call-review/suggestions/${suggestionId}/apply`, { method: "POST", body: "{}" }),
    onSuccess: (data) => {
      setMsg(data.note || "Applied to Knowledge & Pitch draft.");
      qc.invalidateQueries({ queryKey: ["call-review", id] });
      qc.invalidateQueries({ queryKey: ["knowledge-pitch"] });
    },
    onError: (e: Error) => setErr(e.message),
  });

  const d = detail.data;
  if (detail.isLoading) {
    return (
      <>
        <Header title="Call Review" />
        <p className="text-sm text-slate-500">Loading…</p>
      </>
    );
  }
  if (detail.isError || !d) {
    return (
      <>
        <Header title="Call Review" />
        <Alert tone="danger">{(detail.error as Error)?.message || "Not found"}</Alert>
      </>
    );
  }

  const latestJob = d.jobs[0];

  return (
    <>
      <Header title={`Review · ${d.customer_name}`} />
      <p className="mb-3 text-sm text-slate-600">{d.feature_label}</p>
      <div className="mb-3 flex flex-wrap gap-2">
        <Link href="/call-review" className="text-sm text-teal-800 underline">
          Back to list
        </Link>
        <Link href={`/calls/${d.id}`} className="text-sm text-teal-800 underline">
          Open call record
        </Link>
        <Link href="/knowledge" className="text-sm text-teal-800 underline">
          Knowledge & Pitch draft
        </Link>
      </div>
      {msg ? <Alert tone="ok">{msg}</Alert> : null}
      {err ? <Alert tone="danger">{err}</Alert> : null}
      {d.is_demo ? <Alert tone="warn">This is a simulated/demo call record.</Alert> : null}

      <div className="mb-4 grid gap-4 lg:grid-cols-3">
        <Card>
          <CardHeader title="Customer & outcome" />
          <p className="text-sm"><span className="text-slate-500">Customer:</span> {d.customer_name}</p>
          <p className="text-sm"><span className="text-slate-500">Service:</span> {d.service || "—"}</p>
          <p className="text-sm"><span className="text-slate-500">Outcome:</span> {d.outcome}</p>
          <p className="text-sm"><span className="text-slate-500">When:</span> {formatWhen(d.created_at)}</p>
          <p className="text-sm"><span className="text-slate-500">Prompt version:</span> {d.prompt_version_label || "unknown"}</p>
          <Field label="Review status">
            <Select value={d.review_status} onChange={(e) => patchReview.mutate(e.target.value)}>
              <option value="unreviewed">unreviewed</option>
              <option value="in_review">in_review</option>
              <option value="reviewed">reviewed</option>
            </Select>
          </Field>
        </Card>
        <Card>
          <CardHeader title="Summary" />
          <p className="text-sm text-slate-700 whitespace-pre-wrap">{d.summary || "No summary."}</p>
        </Card>
        <Card>
          <CardHeader title="Callback & handoff" />
          <pre className="overflow-auto rounded-md bg-slate-50 p-2 text-xs">{JSON.stringify({ callback: d.callback, handoff: d.handoff }, null, 2)}</pre>
        </Card>
      </div>

      <Card className="mb-4">
        <CardHeader title="Transcript" description="Speaker-labeled when available" />
        {d.transcript_turns?.length ? (
          <div className="max-h-96 space-y-2 overflow-auto">
            {d.transcript_turns.map((t, idx) => (
              <div key={idx} className="rounded-md border border-slate-100 px-3 py-2 text-sm">
                <div className="text-xs font-semibold uppercase text-slate-500">
                  {t.speaker}
                  {t.timing_available && t.timestamp ? ` · ${t.timestamp}` : " · timing unavailable"}
                </div>
                <div className="text-slate-800">{t.text}</div>
              </div>
            ))}
          </div>
        ) : (
          <pre className="max-h-96 overflow-auto whitespace-pre-wrap text-sm">{d.transcript || "No transcript."}</pre>
        )}
      </Card>

      <Card className="mb-4">
        <CardHeader title="Recording" />
        {d.recording_available && d.recording_url ? (
          <audio controls src={d.recording_url} className="w-full">
            Recording playback
          </audio>
        ) : (
          <p className="text-sm text-slate-500">Recording unavailable or not authorized for this record.</p>
        )}
      </Card>

      <Card className="mb-4">
        <CardHeader
          title="Analyze for improvements"
          description="Runs outside the live calling path. Improves prompts/knowledge — does not retrain the model."
        />
        {!d.analysis_configured ? (
          <Alert tone="warn">Analysis provider not configured. Set ANALYSIS_PROVIDER and ANALYSIS_API_KEY on the backend.</Alert>
        ) : null}
        {latestJob ? (
          <p className="mb-2 text-sm text-slate-600">
            Latest job: <Badge>{latestJob.status}</Badge> {latestJob.error_safe || ""}
          </p>
        ) : null}
        <Button onClick={() => analyze.mutate()} disabled={analyze.isPending}>
          Analyze for improvements
        </Button>
      </Card>

      <div className="space-y-4">
        <h2 className="text-lg font-semibold text-slate-900">Suggestions</h2>
        {!d.suggestions.length ? <Alert tone="info">No suggestions yet.</Alert> : null}
        {d.suggestions.map((s) => (
          <Card key={s.id}>
            <div className="mb-2 flex flex-wrap gap-2">
              <Badge tone="info">{s.category}</Badge>
              <Badge>{s.knowledge_section}</Badge>
              <Badge tone={s.status === "applied" ? "ok" : s.status === "rejected" ? "danger" : "neutral"}>{s.status}</Badge>
              {s.conflict_flag ? <Badge tone="warn">conflict</Badge> : null}
            </div>
            {s.conflict_detail ? <Alert tone="warn">{s.conflict_detail}</Alert> : null}
            <p className="text-sm text-slate-700"><strong>Evidence:</strong> “{s.evidence_quote}”</p>
            <p className="text-xs text-slate-500">
              Timestamp: {s.timing_available && s.evidence_timestamp ? s.evidence_timestamp : "unavailable from transcript alone"}
            </p>
            <p className="mt-2 text-sm"><strong>Improvement:</strong> {s.improvement}</p>
            <p className="text-sm"><strong>Why:</strong> {s.explanation}</p>
            <div className="mt-3 grid gap-3 lg:grid-cols-2">
              <div>
                <div className="mb-1 text-xs font-semibold uppercase text-slate-500">Original suggestion</div>
                <pre className="whitespace-pre-wrap rounded-md bg-slate-50 p-3 text-xs">{s.suggested_replacement}</pre>
              </div>
              <div>
                <div className="mb-1 text-xs font-semibold uppercase text-slate-500">Editable replacement</div>
                <TextArea
                  rows={5}
                  value={edits[s.id] ?? s.edited_replacement}
                  disabled={s.status === "applied"}
                  onChange={(e) => setEdits((prev) => ({ ...prev, [s.id]: e.target.value }))}
                />
              </div>
            </div>
            <div className="mt-3 flex flex-wrap gap-2">
              <Button
                variant="secondary"
                disabled={s.status === "applied"}
                onClick={() => patchSuggestion.mutate({ suggestionId: s.id, status: "approved", edited: edits[s.id] })}
              >
                Approve
              </Button>
              <Button
                variant="ghost"
                disabled={s.status === "applied"}
                onClick={() => patchSuggestion.mutate({ suggestionId: s.id, status: "rejected" })}
              >
                Reject
              </Button>
              <Button
                disabled={s.status !== "approved" || s.conflict_flag || applySuggestion.isPending}
                onClick={() => applySuggestion.mutate(s.id)}
              >
                Apply to draft
              </Button>
            </div>
          </Card>
        ))}
      </div>
    </>
  );
}
