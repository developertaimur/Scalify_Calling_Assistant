"use client";

import Link from "next/link";
import { FormEvent, useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Header } from "@/components/layout/header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Alert, EmptyState } from "@/components/ui/alert";
import { Field, Input, TextArea } from "@/components/ui/input";
import { apiFetch } from "@/lib/api/client";
import { formatWhen } from "@/lib/utils";
import { previewTemplate, smsStatusTone } from "@/lib/status";

type Policy = {
  enabled: boolean;
  provider_configured: boolean;
  live_ready?: boolean;
  messaging_provider: string;
  dry_run: boolean;
  delay_minutes_after_no_answer: number;
  max_follow_ups: number;
  sending_hours_start: number;
  sending_hours_end: number;
  timezone_name: string;
  template_body: string;
  default_template: string;
  note: string;
  blockers?: string[];
  sms_from_masked?: string;
  sms_callback_number?: string;
  sender_ready_attested?: boolean;
  webhook_public_url?: string;
};

type VoicemailPolicy = {
  allow_sms_after_voicemail: boolean;
};

type Msg = {
  id: number;
  lead_id: number;
  call_attempt_id: number | null;
  status: string;
  channel: string;
  provider: string;
  purpose: string;
  to_number: string;
  body: string;
  error_detail: string;
  scheduled_for: string | null;
  created_at: string;
};

export default function SmsPage() {
  const qc = useQueryClient();
  const policy = useQuery({ queryKey: ["sms-policy"], queryFn: () => apiFetch<Policy>("/sms/policy") });
  const vm = useQuery({
    queryKey: ["voicemail-policy"],
    queryFn: () => apiFetch<VoicemailPolicy>("/voicemail/policy"),
  });
  const messages = useQuery({
    queryKey: ["sms-messages"],
    queryFn: () => apiFetch<Msg[]>("/sms/messages"),
    refetchInterval: 8000,
  });
  const [draft, setDraft] = useState<Partial<Policy>>({});
  const [dirty, setDirty] = useState(false);
  const [ok, setOk] = useState("");
  const [err, setErr] = useState("");
  const [allowAfterVm, setAllowAfterVm] = useState(true);

  useEffect(() => {
    if (policy.data && !dirty) setDraft(policy.data);
  }, [policy.data, dirty]);
  useEffect(() => {
    if (vm.data) setAllowAfterVm(Boolean(vm.data.allow_sms_after_voicemail));
  }, [vm.data]);

  const save = useMutation({
    mutationFn: async () => {
      await apiFetch("/sms/policy", { method: "PUT", body: JSON.stringify(draft) });
      await apiFetch("/voicemail/policy", {
        method: "PUT",
        body: JSON.stringify({ allow_sms_after_voicemail: allowAfterVm }),
      });
    },
    onSuccess: () => {
      setDirty(false);
      setErr("");
      setOk("SMS follow-up settings saved.");
      qc.invalidateQueries({ queryKey: ["sms-policy"] });
      qc.invalidateQueries({ queryKey: ["voicemail-policy"] });
    },
    onError: (e: Error) => {
      setOk("");
      setErr(e.message);
    },
  });

  const configured = policy.data?.provider_configured;
  const liveReady = Boolean(policy.data?.live_ready);
  const canEnable = Boolean(liveReady || policy.data?.dry_run);
  const blockers = policy.data?.blockers || [];
  const preview = useMemo(
    () =>
      previewTemplate(draft.template_body || policy.data?.default_template || "", {
        customer_name: "Alex Rivera",
        service_phrase: "our website development services",
        callback_number: policy.data?.sms_callback_number || "+13472014234",
      }),
    [draft.template_body, policy.data?.default_template, policy.data?.sms_callback_number],
  );

  function touch(next: Partial<Policy>) {
    setDirty(true);
    setOk("");
    setDraft((d) => ({ ...d, ...next }));
  }

  return (
    <>
      <Header title="SMS" />
      <main className="space-y-4 p-4 sm:p-6">
        <Card className="p-4 text-sm">
          <div className="flex flex-wrap items-center gap-2">
            {configured ? (
              <Badge tone="ok">Provider: {policy.data?.messaging_provider}</Badge>
            ) : (
              <Badge tone="warn">SMS provider not configured</Badge>
            )}
            {liveReady ? <Badge tone="ok">Live SMS ready</Badge> : configured ? <Badge tone="warn">Not live-ready</Badge> : null}
            {policy.data?.dry_run ? <Badge tone="warn">DRY_RUN — simulated sends only</Badge> : null}
            <Badge>{policy.data?.enabled ? "Missed-call SMS on" : "Missed-call SMS off"}</Badge>
            {policy.data?.sms_from_masked ? <Badge>From {policy.data.sms_from_masked}</Badge> : null}
          </div>
          <p className="mt-2 text-slate-700">{policy.data?.note}</p>
          {blockers.length ? (
            <Alert tone="warn" title="Live SMS blockers" className="mt-3">
              <ul className="list-disc space-y-1 pl-4">
                {blockers.map((b) => (
                  <li key={b}>{b}</li>
                ))}
              </ul>
            </Alert>
          ) : null}
          <p className="mt-2 text-xs text-slate-500">
            Schedules on unanswered <code>dial_no_answer</code>, and after voicemail when allowed below. Consent,
            opt-out, recipient-local sending hours, duplicates, and cancel-on-connect stay enforced. Callback in
            text: {policy.data?.sms_callback_number || "+13472014234"} (never used as SMS From). Never labeled
            delivered without Telnyx confirmation.
            {policy.data?.webhook_public_url ? (
              <>
                {" "}
                Messaging webhook: <code>{policy.data.webhook_public_url}</code>
              </>
            ) : null}
          </p>
        </Card>

        <Card>
          <CardHeader
            title="Missed-call follow-up"
            description="Webhook schedules; worker sends. Delay applies after no-answer and after voicemail."
          />
          <form
            className="grid gap-3 p-4 sm:grid-cols-2"
            onSubmit={(e: FormEvent) => {
              e.preventDefault();
              save.mutate();
            }}
          >
            <label className="flex items-center gap-2 text-sm sm:col-span-2">
              <input
                type="checkbox"
                checked={Boolean(draft.enabled)}
                disabled={!canEnable}
                onChange={(e) => touch({ enabled: e.target.checked })}
              />
              Enable missed-call SMS{" "}
              {canEnable ? "" : "(requires Telnyx live-ready config or DRY_RUN simulation)"}
            </label>
            <label className="flex items-center gap-2 text-sm sm:col-span-2">
              <input
                type="checkbox"
                checked={allowAfterVm}
                onChange={(e) => {
                  setDirty(true);
                  setOk("");
                  setAllowAfterVm(e.target.checked);
                }}
              />
              Allow SMS after voicemail
            </label>
            <Field label="Delay minutes (default 2)">
              <Input
                type="number"
                min={1}
                value={draft.delay_minutes_after_no_answer ?? 2}
                onChange={(e) => touch({ delay_minutes_after_no_answer: Number(e.target.value) })}
              />
            </Field>
            <Field label="Max follow-ups">
              <Input
                type="number"
                min={1}
                max={5}
                value={draft.max_follow_ups ?? 1}
                onChange={(e) => touch({ max_follow_ups: Number(e.target.value) })}
              />
            </Field>
            <Field label="Sending hours start (local)">
              <Input
                type="number"
                min={0}
                max={23}
                value={draft.sending_hours_start ?? 9}
                onChange={(e) => touch({ sending_hours_start: Number(e.target.value) })}
              />
            </Field>
            <Field label="Sending hours end (local)">
              <Input
                type="number"
                min={0}
                max={23}
                value={draft.sending_hours_end ?? 17}
                onChange={(e) => touch({ sending_hours_end: Number(e.target.value) })}
              />
            </Field>
            <Field
              label="Policy fallback timezone"
              hint="Sends use each lead’s timezone. If the lead has no timezone, the worker defers — it does not guess."
              className="sm:col-span-2"
            >
              <Input
                value={draft.timezone_name || "America/New_York"}
                onChange={(e) => touch({ timezone_name: e.target.value })}
              />
            </Field>
            <Field
              label="Message template"
              hint="Placeholders: {{customer_name}}, {{service_phrase}}, {{callback_number}}. Inquiry wording only when inquiry_confirmed."
              className="sm:col-span-2"
            >
              <TextArea
                rows={4}
                value={draft.template_body || ""}
                onChange={(e) => touch({ template_body: e.target.value })}
              />
            </Field>
            <div className="sm:col-span-2 rounded-md border border-slate-100 bg-slate-50 p-3 text-xs text-slate-700">
              <div className="font-medium text-slate-800">Preview (sample data)</div>
              <p className="mt-2 whitespace-pre-wrap">{preview}</p>
            </div>
            <div className="sm:col-span-2 flex flex-wrap items-center gap-3">
              <Button type="submit" disabled={save.isPending || !policy.data}>
                {save.isPending ? "Saving…" : "Save settings"}
              </Button>
              <Alert tone="info" className="max-w-md">
                Manual SMS send is unavailable — messages go out automatically after unanswered / voicemail paths.
              </Alert>
              {dirty ? <span className="text-xs text-amber-800">Unsaved changes</span> : null}
              <Link href="/settings" className="text-xs text-teal-800 underline">
                Voicemail callback settings
              </Link>
            </div>
            {ok ? <Alert tone="ok" className="sm:col-span-2">{ok}</Alert> : null}
            {err ? <Alert tone="danger" className="sm:col-span-2">{err}</Alert> : null}
          </form>
        </Card>

        <Card>
          <CardHeader
            title="Scheduled & delivery status"
            description="scheduled → sending → provider_accepted / simulated / failed / cancelled. Delivered only after provider confirmation."
          />
          <ul className="divide-y divide-slate-100 text-sm">
            {(messages.data || []).map((m) => (
              <li key={m.id} id={`sms-${m.id}`} className="px-4 py-3">
                <div className="flex flex-wrap items-center gap-2">
                  <Link href={`/leads`} className="font-medium text-teal-800 hover:underline">
                    Lead #{m.lead_id}
                  </Link>
                  {m.call_attempt_id ? (
                    <Link href={`/calls/${m.call_attempt_id}`} className="text-xs text-teal-800 hover:underline">
                      Call #{m.call_attempt_id}
                    </Link>
                  ) : null}
                  <Badge tone={smsStatusTone(m.status)}>{m.status}</Badge>
                  <span className="text-xs text-slate-500">
                    {m.provider}/{m.channel}
                  </span>
                </div>
                <div className="mt-1 text-xs text-slate-500">
                  {m.scheduled_for ? `Run at ${formatWhen(m.scheduled_for)} · ` : ""}
                  Created {formatWhen(m.created_at)}
                </div>
                {m.error_detail ? (
                  <Alert tone="danger" className="mt-2">
                    {m.error_detail}
                  </Alert>
                ) : (
                  <p className="mt-1 text-xs text-slate-700">{m.body}</p>
                )}
              </li>
            ))}
            {(messages.data || []).length === 0 ? (
              <li>
                <EmptyState title="No SMS attempts stored" description="Messages appear here after unanswered or voicemail follow-ups are scheduled." />
              </li>
            ) : null}
          </ul>
        </Card>
      </main>
    </>
  );
}
