"use client";

import { FormEvent, useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Header } from "@/components/layout/header";
import { Badge } from "@/components/ui/badge";
import { Button, ButtonLink } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Alert } from "@/components/ui/alert";
import { Field, Input, TextArea } from "@/components/ui/input";
import { apiFetch } from "@/lib/api/client";
import { looksLikeE164, previewTemplate } from "@/lib/status";

type Readiness = {
  dry_run: boolean;
  mode: string;
  retell_agent_configured: boolean;
  retell_agent_id_masked: string;
  from_number_masked: string;
  api_key_configured: boolean;
  allowlist_count: number;
  allowed_destination_countries: string[];
  calendar_provider: string;
  messaging_provider: string;
  sheets_status: string;
  calendly_status: string;
  whatsapp_status: string;
  default_transfer_masked: string;
  default_transfer_saved: boolean;
  retell_transfer_sync: string;
  transfer_activation: string;
  issues: string[];
};

type Expert = {
  id: number;
  title: string;
  display_name: string;
  destination_e164: string;
  active: boolean;
  service_codes: string[];
};

type Knowledge = {
  placeholder: boolean;
  prompt_draft_file: string;
  source_file: string;
  note: string;
};

type VoicemailPolicy = {
  enabled: boolean;
  ready: boolean;
  callback_number_e164: string;
  cold_template: string;
  inquiry_template: string;
  allow_sms_after_voicemail: boolean;
  setup_requirements: string[];
  retell_apply: {
    mode: string;
    saved_in_scalify: boolean;
    applied_to_retell_agent_config: boolean;
    applied_on_outbound_create: boolean;
    note: string;
  };
  default_cold_template?: string;
  default_inquiry_template?: string;
};

type SmsPolicy = {
  enabled: boolean;
  delay_minutes_after_no_answer: number;
  provider_configured: boolean;
  messaging_provider: string;
  dry_run: boolean;
  note: string;
};

type Worker = { status: string; last_seen_at?: string | null; detail?: string };

function VoicemailSettingsCard() {
  const qc = useQueryClient();
  const policy = useQuery({
    queryKey: ["voicemail-policy"],
    queryFn: () => apiFetch<VoicemailPolicy>("/voicemail/policy"),
  });
  const [draft, setDraft] = useState<Partial<VoicemailPolicy>>({});
  const [err, setErr] = useState("");
  const [ok, setOk] = useState("");
  const [dirty, setDirty] = useState(false);

  useEffect(() => {
    if (policy.data && !dirty) setDraft(policy.data);
  }, [policy.data, dirty]);

  const callback = (draft.callback_number_e164 || "").trim();
  const callbackValid = !callback || looksLikeE164(callback);

  const samples = useMemo(
    () => ({
      customer_name: "Alex Rivera",
      service_needed: "website development",
      callback_number: callback || "+1XXXXXXXXXX",
    }),
    [callback],
  );

  const save = useMutation({
    mutationFn: () => apiFetch("/voicemail/policy", { method: "PUT", body: JSON.stringify(draft) }),
    onSuccess: () => {
      setErr("");
      setOk("Voicemail settings saved in Scalify.");
      setDirty(false);
      qc.invalidateQueries({ queryKey: ["voicemail-policy"] });
    },
    onError: (e: Error) => {
      setOk("");
      setErr(e.message);
    },
  });

  const p = policy.data;
  return (
    <Card>
      <CardHeader
        title="3. Voicemail and callback number"
        description="Customers who get a voicemail are asked to call this number back. It is not assumed from your outbound caller ID."
      />
      <form
        className="grid gap-3 p-4 sm:grid-cols-2"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          if (!callbackValid) {
            setErr("Callback number must look like E.164 (e.g. +12015550123).");
            return;
          }
          save.mutate();
        }}
      >
        <div className="sm:col-span-2 flex flex-wrap gap-2 text-xs">
          <Badge tone={p?.ready ? "ok" : "warn"}>{p?.ready ? "Ready for per-call override" : "Setup required"}</Badge>
          <Badge tone="info">Saved locally in Scalify</Badge>
          <Badge tone="warn">Not auto-written to Retell agent</Badge>
          <Badge tone={p?.retell_apply?.applied_on_outbound_create ? "ok" : "neutral"}>
            {p?.retell_apply?.applied_on_outbound_create
              ? "Will apply on next outbound create_phone_call"
              : "Hang up on voicemail until ready"}
          </Badge>
        </div>
        {(p?.setup_requirements || []).map((s) => (
          <Alert key={s} tone="warn" className="sm:col-span-2">
            {s}
          </Alert>
        ))}
        <Field label="Verified business callback number (E.164)" hint="International format starting with +" className="sm:col-span-2">
          <Input
            value={draft.callback_number_e164 || ""}
            onChange={(e) => {
              setDirty(true);
              setOk("");
              setDraft({ ...draft, callback_number_e164: e.target.value });
            }}
            placeholder="+12015550123"
            aria-invalid={!callbackValid}
          />
        </Field>
        {!callbackValid ? (
          <p className="sm:col-span-2 text-xs text-rose-700">Use E.164 like +12015550123 (8–15 digits after +).</p>
        ) : null}
        <label className="flex items-center gap-2 text-sm sm:col-span-2">
          <input
            type="checkbox"
            checked={Boolean(draft.enabled)}
            disabled={!callback && !p?.callback_number_e164}
            onChange={(e) => {
              setDirty(true);
              setOk("");
              setDraft({ ...draft, enabled: e.target.checked });
            }}
          />
          Enable personalized voicemail (requires callback number)
        </label>
        <Field label="Cold outreach template" className="sm:col-span-2">
          <TextArea
            rows={3}
            value={draft.cold_template || ""}
            onChange={(e) => {
              setDirty(true);
              setOk("");
              setDraft({ ...draft, cold_template: e.target.value });
            }}
          />
        </Field>
        <Field
          label="Confirmed inquiry template"
          hint="Used only when lead.inquiry_confirmed is explicitly true"
          className="sm:col-span-2"
        >
          <TextArea
            rows={3}
            value={draft.inquiry_template || ""}
            onChange={(e) => {
              setDirty(true);
              setOk("");
              setDraft({ ...draft, inquiry_template: e.target.value });
            }}
          />
        </Field>
        <label className="flex items-center gap-2 text-sm sm:col-span-2">
          <input
            type="checkbox"
            checked={Boolean(draft.allow_sms_after_voicemail)}
            onChange={(e) => {
              setDirty(true);
              setOk("");
              setDraft({ ...draft, allow_sms_after_voicemail: e.target.checked });
            }}
          />
          Allow missed-call SMS after voicemail (delay configured on SMS page)
        </label>
        <div className="sm:col-span-2 rounded-md border border-slate-100 bg-slate-50 p-3 text-xs text-slate-700">
          <div className="font-medium text-slate-800">Preview (sample data — not a live lead)</div>
          <p className="mt-2 whitespace-pre-wrap">
            {previewTemplate(draft.cold_template || "", samples)}
          </p>
          <p className="mt-3 border-t border-slate-200 pt-2 whitespace-pre-wrap">
            {previewTemplate(draft.inquiry_template || "", samples)}
          </p>
        </div>
        <p className="sm:col-span-2 text-xs text-slate-500">{p?.retell_apply?.note}</p>
        <div className="sm:col-span-2 flex flex-wrap items-center gap-3">
          <Button type="submit" disabled={save.isPending || !policy.data || !callbackValid}>
            {save.isPending ? "Saving…" : "Save voicemail settings"}
          </Button>
          {dirty ? <span className="text-xs text-amber-800">Unsaved changes</span> : null}
        </div>
        {ok ? <Alert tone="ok" className="sm:col-span-2">{ok}</Alert> : null}
        {err ? <Alert tone="danger" className="sm:col-span-2">{err}</Alert> : null}
      </form>
    </Card>
  );
}

export default function SettingsPage() {
  const qc = useQueryClient();
  const readiness = useQuery({ queryKey: ["readiness"], queryFn: () => apiFetch<Readiness>("/readiness") });
  const experts = useQuery({ queryKey: ["experts"], queryFn: () => apiFetch<Expert[]>("/experts") });
  const knowledge = useQuery({ queryKey: ["knowledge"], queryFn: () => apiFetch<Knowledge>("/knowledge/status") });
  const sms = useQuery({ queryKey: ["sms-policy"], queryFn: () => apiFetch<SmsPolicy>("/sms/policy") });
  const worker = useQuery({ queryKey: ["worker"], queryFn: () => apiFetch<Worker>("/ops/worker") });
  const [salesNumber, setSalesNumber] = useState("");
  const [title, setTitle] = useState("Sales specialist");
  const [msg, setMsg] = useState("");
  const [transferDirty, setTransferDirty] = useState(false);

  useEffect(() => {
    const first = experts.data?.[0];
    if (first && !transferDirty) {
      setSalesNumber(first.destination_e164);
      setTitle(first.title || "Sales specialist");
    }
  }, [experts.data, transferDirty]);

  const saveExpert = useMutation({
    mutationFn: async () => {
      const existing = experts.data?.[0];
      if (existing) {
        return apiFetch(`/experts/${existing.id}`, {
          method: "PATCH",
          body: JSON.stringify({
            title,
            display_name: title,
            destination_e164: salesNumber,
            destination_kind: "phone",
            active: true,
            service_codes: ["website_development", "google_ads", "meta_ads", "graphic_design"],
          }),
        });
      }
      return apiFetch("/experts", {
        method: "POST",
        body: JSON.stringify({
          title,
          display_name: title,
          destination_e164: salesNumber,
          destination_kind: "phone",
          service_codes: ["website_development", "google_ads", "meta_ads", "graphic_design"],
        }),
      });
    },
    onSuccess: () => {
      setTransferDirty(false);
      setMsg(
        "Saved in Scalify routing. Retell Transfer Call still needs manual agent setup. Status: Saved locally · Manual Retell setup required · Untested.",
      );
      qc.invalidateQueries({ queryKey: ["experts"] });
      qc.invalidateQueries({ queryKey: ["readiness"] });
    },
    onError: (e: Error) => setMsg(e.message),
  });

  const r = readiness.data;
  const transferOk = looksLikeE164(salesNumber.trim());

  return (
    <>
      <Header title="Settings" />
      <main className="space-y-4 p-4 sm:p-6">
        <Card>
          <CardHeader title="1. Agent and Retell connection" description="Configured via backend environment — not editable here" />
          <div className="grid gap-2 p-4 text-sm sm:grid-cols-2">
            <div>
              Mode: <Badge>{r?.mode || "…"}</Badge>
            </div>
            <div>API key: {r?.api_key_configured ? "Configured (masked)" : "Missing"}</div>
            <div>Agent: {r?.retell_agent_configured ? r.retell_agent_id_masked : "Missing"}</div>
            <div>From number: {r?.from_number_masked || "Missing"}</div>
            <div>Allowlisted test numbers: {r?.allowlist_count ?? 0}</div>
            <div>Countries: {(r?.allowed_destination_countries || []).join(", ") || "—"}</div>
          </div>
          <p className="px-4 pb-4 text-xs text-slate-500">
            Change live vs simulation with backend <code>DRY_RUN</code> in <code>.env</code>, then restart. Secrets stay
            server-side.
          </p>
        </Card>

        <Card>
          <CardHeader
            title="2. Transfer routing and Zoom Phone number"
            description="Interested customers who agree are transferred here. Sales answers on Zoom Phone — not in this browser."
          />
          <form
            className="space-y-3 p-4"
            onSubmit={(e: FormEvent) => {
              e.preventDefault();
              if (!transferOk) {
                setMsg("Transfer number must be E.164, e.g. +12015550123.");
                return;
              }
              saveExpert.mutate();
            }}
          >
            <Field label="Expert title (spoken role)">
              <Input
                value={title}
                onChange={(e) => {
                  setTransferDirty(true);
                  setTitle(e.target.value);
                }}
              />
            </Field>
            <Field label="Sales transfer number (E.164)" hint="Zoom Phone callable number">
              <Input
                value={salesNumber}
                onChange={(e) => {
                  setTransferDirty(true);
                  setSalesNumber(e.target.value);
                }}
                placeholder="+1…"
                required
              />
            </Field>
            <div className="flex flex-wrap gap-2 text-xs">
              <Badge tone={r?.default_transfer_saved ? "ok" : "warn"}>
                {r?.default_transfer_saved ? "Saved in Scalify" : "Missing"}
              </Badge>
              <Badge tone="warn">Pending Retell setup (manual)</Badge>
              <Badge tone="neutral">Configured but untested</Badge>
            </div>
            <Button type="submit" disabled={saveExpert.isPending || !transferOk}>
              {saveExpert.isPending ? "Saving…" : "Save transfer number"}
            </Button>
            {msg ? <Alert tone={msg.includes("Saved") ? "ok" : "danger"}>{msg}</Alert> : null}
          </form>
        </Card>

        <IdentitySettingsCard />
        <TransferDiagnosisCard />

        <VoicemailSettingsCard />

        <Card>
          <CardHeader
            title="4. SMS follow-up"
            description="Detailed controls live on the SMS page. Settings here show connection status only."
          />
          <div className="space-y-2 p-4 text-sm">
            <div className="flex flex-wrap gap-2">
              <Badge tone={sms.data?.provider_configured ? "ok" : "warn"}>
                Provider: {sms.data?.messaging_provider || r?.messaging_provider || "stub"}
              </Badge>
              <Badge>{sms.data?.enabled ? "Missed-call SMS on" : "Missed-call SMS off"}</Badge>
              <Badge tone="info">Default delay {sms.data?.delay_minutes_after_no_answer ?? 10} min</Badge>
            </div>
            <p className="text-xs text-slate-600">{sms.data?.note || "Open the SMS page to edit templates and delay."}</p>
            <ButtonLink href="/sms" variant="secondary">
              Open SMS settings
            </ButtonLink>
          </div>
        </Card>

        <Card>
          <CardHeader
            title="5. Campaign defaults and calling hours"
            description="Per-campaign hours and limits are set when you create or edit a campaign."
          />
          <div className="space-y-2 p-4 text-sm text-slate-700">
            <p>Typical defaults: 9–17 local, daily limit 50, one attempt per lead.</p>
            <p className="text-xs text-slate-500">
              Callback preferences are not calendar bookings. Calendly:{" "}
              <Badge>{r?.calendly_status || "Coming later / Not connected"}</Badge>
            </p>
            <ButtonLink href="/campaigns" variant="secondary">
              Manage campaigns
            </ButtonLink>
          </div>
        </Card>

        <Card>
          <CardHeader title="6. Test mode and system status" />
          <div className="grid gap-2 p-4 text-sm sm:grid-cols-2">
            <div>
              Test mode: <Badge tone={r?.dry_run ? "info" : "warn"}>{r?.dry_run ? "DRY_RUN / simulation" : "Live test"}</Badge>
            </div>
            <div>
              Worker:{" "}
              <Badge tone={worker.data?.status === "ok" ? "ok" : worker.data?.status === "stale" ? "warn" : "neutral"}>
                {worker.data?.status || "unknown"}
              </Badge>
            </div>
            <div>Google Sheets: <Badge tone="warn">{r?.sheets_status}</Badge></div>
            <div>WhatsApp: <Badge>{r?.whatsapp_status}</Badge></div>
            <div className="sm:col-span-2 text-xs text-slate-500">
              Agent behaviour docs remain local ({knowledge.data?.prompt_draft_file || "RETELL_PROMPT_DRAFT.md"}) and are
              not auto-applied to Retell.
            </div>
          </div>
          <div className="flex flex-wrap gap-2 border-t border-slate-100 p-4">
            <ButtonLink href="/login" variant="secondary">
              Login
            </ButtonLink>
            <Button
              variant="secondary"
              onClick={() => fetch("/api/auth/logout", { method: "POST" }).then(() => (window.location.href = "/login"))}
            >
              Logout
            </Button>
          </div>
        </Card>
      </main>
    </>
  );
}

type OperatorSettings = {
  agent_display_name: string;
  specialist_name: string;
  specialist_named_person: boolean;
  shared_sales_queue: boolean;
  speak_specialist_name: boolean;
};

function IdentitySettingsCard() {
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["operator-settings"],
    queryFn: () => apiFetch<OperatorSettings>("/ops/operator-settings"),
  });
  const [agent, setAgent] = useState("Amy");
  const [specialist, setSpecialist] = useState("Jim");
  const [named, setNamed] = useState(true);
  const [shared, setShared] = useState(false);
  const [note, setNote] = useState("");

  useEffect(() => {
    if (!q.data) return;
    setAgent(q.data.agent_display_name);
    setSpecialist(q.data.specialist_name);
    setNamed(q.data.specialist_named_person);
    setShared(q.data.shared_sales_queue);
  }, [q.data]);

  const save = useMutation({
    mutationFn: () =>
      apiFetch("/ops/operator-settings", {
        method: "PUT",
        body: JSON.stringify({
          agent_display_name: agent,
          specialist_name: specialist,
          specialist_named_person: named,
          shared_sales_queue: shared,
        }),
      }),
    onSuccess: () => {
      setNote("Saved. Publish Knowledge & Pitch so Amy/Jim names reach the published Retell prompt.");
      qc.invalidateQueries({ queryKey: ["operator-settings"] });
    },
    onError: (e: Error) => setNote(e.message),
  });

  return (
    <Card>
      <CardHeader
        title="3. Agent and specialist names"
        description="Amy is the AI assistant. Jim is only spoken when the route is assigned to a named person (not a shared queue)."
      />
      <div className="space-y-3 p-4">
        <Field label="Agent display name">
          <Input value={agent} onChange={(e) => setAgent(e.target.value)} />
        </Field>
        <Field label="Assigned specialist name">
          <Input value={specialist} onChange={(e) => setSpecialist(e.target.value)} />
        </Field>
        <label className="flex items-center gap-2 text-sm text-slate-700">
          <input type="checkbox" checked={named} onChange={(e) => setNamed(e.target.checked)} />
          Specialist is a named person (speak the name when asked)
        </label>
        <label className="flex items-center gap-2 text-sm text-slate-700">
          <input type="checkbox" checked={shared} onChange={(e) => setShared(e.target.checked)} />
          Shared sales queue (say “our specialist”, never promise Jim)
        </label>
        <p className="text-xs text-slate-500">
          Spoken specialist label now:{" "}
          <strong>{shared || !named ? "our specialist" : specialist || "Jim"}</strong>. Keep Marissa voice in Retell.
        </p>
        <Button type="button" disabled={save.isPending} onClick={() => save.mutate()}>
          {save.isPending ? "Saving…" : "Save names"}
        </Button>
        {note ? <Alert tone={note.includes("Saved") ? "ok" : "danger"}>{note}</Alert> : null}
      </div>
    </Card>
  );
}

function TransferDiagnosisCard() {
  const q = useQuery({
    queryKey: ["transfer-diagnosis"],
    queryFn: () => apiFetch<Record<string, unknown>>("/ops/transfer-diagnosis"),
    staleTime: 30_000,
  });
  const d = q.data;
  return (
    <Card>
      <CardHeader
        title="Transfer diagnosis"
        description="Evidence from recent live attempts and Retell tool wiring — no new calls placed."
      />
      <div className="space-y-2 p-4 text-sm">
        {q.isLoading ? <p className="text-slate-500">Inspecting…</p> : null}
        {q.isError ? <Alert tone="danger">{(q.error as Error).message}</Alert> : null}
        {d ? (
          <>
            <Alert tone="warn" title="Primary cause">
              {String(d.primary_cause || "")}
            </Alert>
            <div className="text-xs text-slate-600">
              Focus attempt: {String(d.focus_attempt_id ?? "—")} · transfer={String(d.focus_transfer_status ?? "—")} ·
              save_handoff={String(d.save_handoff_invoked)} · customer_agreed={String(d.customer_agreed_to_transfer)}
            </div>
            <ul className="list-disc space-y-1 pl-5 text-xs text-slate-700">
              {(Array.isArray(d.causes) ? d.causes : []).slice(0, 6).map((c: string) => (
                <li key={c}>{c}</li>
              ))}
            </ul>
            <p className="text-xs text-slate-500">{String(d.required_flow || "")}</p>
            <ul className="list-disc space-y-1 pl-5 text-xs text-slate-600">
              {(Array.isArray(d.manual_steps_still_required) ? d.manual_steps_still_required : []).map((s: string) => (
                <li key={s}>{s}</li>
              ))}
            </ul>
          </>
        ) : null}
      </div>
    </Card>
  );
}
