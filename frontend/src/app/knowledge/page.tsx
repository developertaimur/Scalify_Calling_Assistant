"use client";

import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { Header } from "@/components/layout/header";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Field, Input, TextArea } from "@/components/ui/input";
import { apiFetch } from "@/lib/api/client";

type Content = {
  business_facts: {
    company_information: string;
    services: Record<string, string>;
    faqs: string;
    allowed_claims: string;
  };
  conversation: {
    opening_greeting: string;
    main_pitch: string;
    service_questions: Record<string, string>;
    objection_responses: string;
    interested_guidance: string;
    busy_guidance: string;
    callback_guidance: string;
    transfer_guidance: string;
  };
  begin_message: string;
};

type Workspace = {
  publish_status: string;
  publish_error: string;
  conflict_detected: boolean;
  conflict_detail: string;
  draft: {
    content: Content;
    generated_prompt: string;
    begin_message: string;
    updated_at?: string | null;
    updated_by?: string;
  };
  published: null | {
    version_id: number;
    version_number: number;
    generated_prompt: string;
    begin_message: string;
    published_at?: string | null;
    published_by?: string;
    remote_verified: boolean;
  };
  voicemail_note: string;
  outbound_version_note: string;
  retell_agent_configured: boolean;
};

type Version = {
  id: number;
  version_number: number;
  kind: string;
  remote_verified: boolean;
  created_at?: string | null;
  published_at?: string | null;
  published_by?: string;
};

function statusTone(status: string) {
  if (status === "published") return "ok" as const;
  if (status === "publishing") return "warn" as const;
  if (status === "failed") return "danger" as const;
  return "neutral" as const;
}

export default function KnowledgePitchPage() {
  const qc = useQueryClient();
  const ws = useQuery({
    queryKey: ["knowledge-pitch"],
    queryFn: () => apiFetch<Workspace>("/knowledge-pitch"),
  });
  const versions = useQuery({
    queryKey: ["knowledge-versions"],
    queryFn: () => apiFetch<{ items: Version[] }>("/knowledge-pitch/versions"),
  });
  const [draft, setDraft] = useState<Content | null>(null);
  const [showPreview, setShowPreview] = useState(false);
  const [showCompare, setShowCompare] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    if (ws.data?.draft?.content) setDraft(structuredClone(ws.data.draft.content));
  }, [ws.data]);

  const dirty = useMemo(() => {
    if (!draft || !ws.data) return false;
    return JSON.stringify(draft) !== JSON.stringify(ws.data.draft.content);
  }, [draft, ws.data]);

  const save = useMutation({
    mutationFn: () => apiFetch<Workspace>("/knowledge-pitch/draft", { method: "PUT", body: JSON.stringify({ content: draft }) }),
    onSuccess: (data) => {
      setMessage("Draft saved.");
      setError("");
      qc.setQueryData(["knowledge-pitch"], data);
    },
    onError: (e: Error) => setError(e.message),
  });
  const clear = useMutation({
    mutationFn: () => apiFetch<Workspace>("/knowledge-pitch/clear-draft", { method: "POST", body: "{}" }),
    onSuccess: (data) => {
      setMessage("Draft cleared to published (or defaults).");
      qc.setQueryData(["knowledge-pitch"], data);
      setDraft(structuredClone(data.draft.content));
    },
    onError: (e: Error) => setError(e.message),
  });
  const publish = useMutation({
    mutationFn: (force: boolean) =>
      apiFetch<{ ok: boolean; publish_status: string; error?: string; conflict_detected?: boolean; conflict_detail?: string }>(
        "/knowledge-pitch/publish",
        { method: "POST", body: JSON.stringify({ confirm: true, force }) },
      ),
    onSuccess: async (data) => {
      await qc.invalidateQueries({ queryKey: ["knowledge-pitch"] });
      await qc.invalidateQueries({ queryKey: ["knowledge-versions"] });
      if (data.ok) setMessage("Published and verified on Retell.");
      else setError(data.error || data.conflict_detail || "Publish failed.");
    },
    onError: (e: Error) => setError(e.message),
  });
  const restore = useMutation({
    mutationFn: (id: number) => apiFetch<Workspace>(`/knowledge-pitch/versions/${id}/restore`, { method: "POST", body: "{}" }),
    onSuccess: (data) => {
      setMessage(`Restored version as draft.`);
      qc.setQueryData(["knowledge-pitch"], data);
      setDraft(structuredClone(data.draft.content));
    },
    onError: (e: Error) => setError(e.message),
  });
  const compare = useQuery({
    queryKey: ["knowledge-compare"],
    queryFn: () =>
      apiFetch<{
        draft_prompt: string;
        published_prompt: string;
        draft_begin_message: string;
        published_begin_message: string;
        has_published: boolean;
      }>("/knowledge-pitch/compare"),
    enabled: showCompare,
  });

  if (ws.isLoading || !draft) {
    return (
      <>
        <Header title="Knowledge & Pitch" />
        <p className="text-sm text-slate-500">Loading…</p>
      </>
    );
  }
  if (ws.isError) {
    return (
      <>
        <Header title="Knowledge & Pitch" />
        <Alert tone="danger">{(ws.error as Error).message}</Alert>
      </>
    );
  }

  const status = ws.data?.publish_status || "draft";
  const setFact = (key: keyof Content["business_facts"], value: string) =>
    setDraft((d) => (d ? { ...d, business_facts: { ...d.business_facts, [key]: value } } : d));
  const setService = (key: string, value: string) =>
    setDraft((d) =>
      d
        ? {
            ...d,
            business_facts: {
              ...d.business_facts,
              services: { ...d.business_facts.services, [key]: value },
            },
          }
        : d,
    );
  const setConvo = (key: keyof Content["conversation"], value: string) =>
    setDraft((d) => (d ? { ...d, conversation: { ...d.conversation, [key]: value } } : d));
  const setQuestion = (key: string, value: string) =>
    setDraft((d) =>
      d
        ? {
            ...d,
            conversation: {
              ...d.conversation,
              service_questions: { ...d.conversation.service_questions, [key]: value },
            },
          }
        : d,
    );

  return (
    <>
      <Header title="Knowledge & Pitch" />
      <p className="mb-4 text-sm text-slate-600">
        Edit approved facts and conversation guidance. Publishing to Retell is a separate explicit action.
      </p>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <Badge tone={statusTone(status)}>{status}</Badge>
        {dirty ? <Badge tone="warn">Unsaved changes</Badge> : null}
        {ws.data?.conflict_detected ? <Badge tone="danger">Remote conflict</Badge> : null}
      </div>
      {message ? <Alert tone="ok">{message}</Alert> : null}
      {error ? <Alert tone="danger">{error}</Alert> : null}
      {ws.data?.publish_error ? <Alert tone="danger">{ws.data.publish_error}</Alert> : null}
      {ws.data?.conflict_detail ? <Alert tone="warn">{ws.data.conflict_detail}</Alert> : null}

      <div className="mb-4 flex flex-wrap gap-2">
        <Button
          onClick={() => save.mutate()}
          disabled={!dirty || save.isPending}
          title={!dirty ? "No unsaved draft changes" : undefined}
        >
          Save Draft
        </Button>
        <Button variant="secondary" onClick={() => setShowPreview((v) => !v)}>
          {showPreview ? "Hide preview" : "Preview prompt"}
        </Button>
        <Button variant="secondary" onClick={() => setShowCompare((v) => !v)}>
          Compare draft / published
        </Button>
        <Button
          variant="secondary"
          onClick={() => {
            if (confirm("Publish draft to Retell? This updates the live agent prompt after verification.")) {
              publish.mutate(false);
            }
          }}
          disabled={!ws.data?.retell_agent_configured || publish.isPending}
          title={
            !ws.data?.retell_agent_configured
              ? "Configure Retell agent ID in backend .env first"
              : undefined
          }
        >
          Publish to Retell
        </Button>
        {ws.data?.conflict_detected ? (
          <Button
            variant="danger"
            onClick={() => {
              if (confirm("Force publish and overwrite Retell changes detected outside Scalify?")) {
                publish.mutate(true);
              }
            }}
          >
            Force publish
          </Button>
        ) : null}
        <Button variant="ghost" onClick={() => clear.mutate()} disabled={clear.isPending}>
          Clear Draft
        </Button>
        <Link href="/settings" className="text-sm text-teal-800 underline self-center">
          Voicemail settings
        </Link>
      </div>

      <Alert tone="info">{ws.data?.voicemail_note}</Alert>
      <p className="mb-4 text-xs text-slate-500">{ws.data?.outbound_version_note}</p>

      {showPreview ? (
        <Card className="mb-4">
          <CardHeader title="Generated prompt preview" description="Includes immutable safety rules" />
          <pre className="max-h-96 overflow-auto whitespace-pre-wrap rounded-md bg-slate-50 p-3 text-xs text-slate-800">
            {ws.data?.draft.generated_prompt}
          </pre>
          <Field label="Begin message">
            <TextArea rows={2} readOnly value={draft.begin_message || draft.conversation.opening_greeting} />
          </Field>
        </Card>
      ) : null}

      {showCompare ? (
        <Card className="mb-4">
          <CardHeader title="Draft vs published" />
          {compare.isLoading ? <p className="text-sm text-slate-500">Loading comparison…</p> : null}
          {compare.data ? (
            <div className="grid gap-3 lg:grid-cols-2">
              <div>
                <div className="mb-1 text-xs font-semibold uppercase text-slate-500">Draft</div>
                <pre className="max-h-80 overflow-auto whitespace-pre-wrap rounded-md bg-slate-50 p-3 text-xs">{compare.data.draft_prompt}</pre>
              </div>
              <div>
                <div className="mb-1 text-xs font-semibold uppercase text-slate-500">Published</div>
                <pre className="max-h-80 overflow-auto whitespace-pre-wrap rounded-md bg-slate-50 p-3 text-xs">
                  {compare.data.has_published ? compare.data.published_prompt : "No verified published version yet."}
                </pre>
              </div>
            </div>
          ) : null}
        </Card>
      ) : null}

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader title="Business facts" description="Approved knowledge only — separate from conversation instructions" />
          <Field label="Company information">
            <TextArea rows={4} value={draft.business_facts.company_information} onChange={(e) => setFact("company_information", e.target.value)} />
          </Field>
          {(["google_ads", "meta_ads", "website_development", "graphic_design"] as const).map((key) => (
            <Field key={key} label={key.replaceAll("_", " ")}>
              <TextArea rows={3} value={draft.business_facts.services[key] || ""} onChange={(e) => setService(key, e.target.value)} />
            </Field>
          ))}
          <Field label="Approved FAQs">
            <TextArea rows={4} value={draft.business_facts.faqs} onChange={(e) => setFact("faqs", e.target.value)} />
          </Field>
          <Field label="Allowed claims / evidence">
            <TextArea rows={3} value={draft.business_facts.allowed_claims} onChange={(e) => setFact("allowed_claims", e.target.value)} />
          </Field>
        </Card>

        <Card>
          <CardHeader title="Conversation instructions" description="Greeting, pitch, objections, busy/callback/transfer guidance" />
          <Field label="Opening greeting">
            <TextArea
              rows={3}
              value={draft.conversation.opening_greeting}
              onChange={(e) => {
                setConvo("opening_greeting", e.target.value);
                setDraft((d) => (d ? { ...d, begin_message: e.target.value } : d));
              }}
            />
          </Field>
          <Field label="Begin message (Retell welcome — kept consistent with opening)">
            <TextArea rows={2} value={draft.begin_message} onChange={(e) => setDraft((d) => (d ? { ...d, begin_message: e.target.value } : d))} />
          </Field>
          <Field label="Main pitch">
            <TextArea rows={3} value={draft.conversation.main_pitch} onChange={(e) => setConvo("main_pitch", e.target.value)} />
          </Field>
          {(["google_ads", "meta_ads", "website_development", "graphic_design"] as const).map((key) => (
            <Field key={key} label={`Question: ${key.replaceAll("_", " ")}`}>
              <Input value={draft.conversation.service_questions[key] || ""} onChange={(e) => setQuestion(key, e.target.value)} />
            </Field>
          ))}
          <Field label="Objection responses">
            <TextArea rows={3} value={draft.conversation.objection_responses} onChange={(e) => setConvo("objection_responses", e.target.value)} />
          </Field>
          <Field label="Interested">
            <TextArea rows={3} value={draft.conversation.interested_guidance} onChange={(e) => setConvo("interested_guidance", e.target.value)} />
          </Field>
          <Field label="Busy">
            <TextArea rows={3} value={draft.conversation.busy_guidance} onChange={(e) => setConvo("busy_guidance", e.target.value)} />
          </Field>
          <Field label="Callback">
            <TextArea rows={3} value={draft.conversation.callback_guidance} onChange={(e) => setConvo("callback_guidance", e.target.value)} />
          </Field>
          <Field label="Transfer">
            <TextArea rows={3} value={draft.conversation.transfer_guidance} onChange={(e) => setConvo("transfer_guidance", e.target.value)} />
          </Field>
        </Card>
      </div>

      <Card className="mt-4">
        <CardHeader title="Version history" description="Restore a previous version as a draft (does not publish)" />
        {!versions.data?.items?.length ? <p className="text-sm text-slate-500">No versions yet.</p> : null}
        <ul className="space-y-2">
          {(versions.data?.items || []).map((v) => (
            <li key={v.id} className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-slate-200 px-3 py-2 text-sm">
              <div>
                <span className="font-medium">v{v.version_number}</span>{" "}
                <Badge tone={v.remote_verified ? "ok" : "neutral"}>{v.remote_verified ? "verified" : v.kind}</Badge>
                <div className="text-xs text-slate-500">
                  {v.published_at || v.created_at || ""} {v.published_by ? `· ${v.published_by}` : ""}
                </div>
              </div>
              <Button variant="secondary" onClick={() => restore.mutate(v.id)}>
                Restore as draft
              </Button>
            </li>
          ))}
        </ul>
      </Card>
    </>
  );
}
