"use client";

import { FormEvent, useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Header } from "@/components/layout/header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Alert, EmptyState } from "@/components/ui/alert";
import { Field, Input, Select, TextArea } from "@/components/ui/input";
import { ApiError, apiFetch } from "@/lib/api/client";
import { usePollInterval } from "@/hooks/use-poll";
import { SERVICE_OPTIONS, serviceLabel } from "@/lib/status";
import { LeadLivePanel } from "@/components/lead-live-panel";

type Lead = {
  id: number;
  name: string;
  phone_e164: string;
  company: string;
  service_needed: string;
  status: string;
  source: string;
  notes?: string;
  do_not_contact: boolean;
  contact_permission: string;
  inquiry_confirmed?: boolean;
  timezone_name?: string | null;
  call_blockers?: string[];
  live_status?: string;
  live_call_id?: number | null;
};

function liveTone(status?: string): "ok" | "warn" | "info" | "neutral" | "danger" {
  if (status === "Connected" || status === "Transferring") return "ok";
  if (status === "Dialing" || status === "Queued") return "warn";
  if (status === "Failed") return "danger";
  if (status === "Ended") return "info";
  return "neutral";
}

const PAGE_SIZE = 25;

export default function LeadsPage() {
  const qc = useQueryClient();
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<number | null>(null);
  const [showImport, setShowImport] = useState(false);
  const [form, setForm] = useState({
    name: "",
    phone: "",
    company: "",
    service_needed: "website_development",
    contact_permission: "unknown",
    inquiry_confirmed: false,
    timezone_name: "America/New_York",
    notes: "",
  });
  const [error, setError] = useState("");
  const [callMsg, setCallMsg] = useState("");
  const [useGlmTest, setUseGlmTest] = useState(false);
  const interval = usePollInterval(12000);

  const glmReady = useQuery({
    queryKey: ["glm-live-readiness"],
    queryFn: () =>
      apiFetch<{
        selectable_for_manual_calls: boolean;
        model_configured: string;
        blockers: string[];
      }>("/glm-live/readiness"),
    staleTime: 30_000,
  });

  useEffect(() => {
    if (typeof window !== "undefined" && new URLSearchParams(window.location.search).get("import") === "1") {
      setShowImport(true);
    }
  }, []);

  const list = useQuery({
    queryKey: ["leads", q, status, page],
    queryFn: () =>
      apiFetch<{ items: Lead[]; total: number; page: number; page_size: number }>(
        `/search/leads?q=${encodeURIComponent(q)}&status=${encodeURIComponent(status)}&page=${page}&page_size=${PAGE_SIZE}`,
      ),
    refetchInterval: interval,
  });

  const detail = useQuery({
    queryKey: ["lead", selected],
    enabled: selected != null,
    queryFn: () => apiFetch<Lead>(`/leads/${selected}`),
  });

  // Auto-select the first visible lead so Call this lead is immediately available.
  useEffect(() => {
    const items = list.data?.items || [];
    if (!items.length) return;
    if (selected != null && items.some((l) => l.id === selected)) return;
    const preferred = items.find((l) => !(l.call_blockers || []).length) || items[0];
    setSelected(preferred.id);
  }, [list.data?.items, selected]);

  const create = useMutation({
    mutationFn: () => apiFetch("/leads", { method: "POST", body: JSON.stringify(form) }),
    onSuccess: () => {
      setError("");
      qc.invalidateQueries({ queryKey: ["leads"] });
      setForm({ ...form, name: "", phone: "", company: "", notes: "", inquiry_confirmed: false });
    },
    onError: (e: Error) => setError(e.message),
  });

  const markDnc = useMutation({
    mutationFn: (id: number) =>
      apiFetch(`/leads/${id}`, {
        method: "PATCH",
        body: JSON.stringify({ do_not_contact: true, status: "do_not_contact" }),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["leads"] });
      qc.invalidateQueries({ queryKey: ["lead", selected] });
    },
  });

  const setInquiry = useMutation({
    mutationFn: ({ id, inquiry_confirmed }: { id: number; inquiry_confirmed: boolean }) =>
      apiFetch(`/leads/${id}`, {
        method: "PATCH",
        body: JSON.stringify({ inquiry_confirmed }),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["leads"] });
      qc.invalidateQueries({ queryKey: ["lead", selected] });
    },
  });

  const simulate = useMutation({
    mutationFn: async (id: number) => {
      const token = await apiFetch<{ client_token: string }>("/client-token");
      return apiFetch<{ ok: boolean; attempt_id?: number; error_message?: string; duplicate?: boolean }>(
        `/leads/${id}/simulate`,
        {
          method: "POST",
          body: JSON.stringify({ scenario: "interested", client_token: token.client_token }),
        },
      );
    },
    onSuccess: (res) => {
      setCallMsg(res.duplicate ? "Duplicate simulate request ignored." : `Simulation queued (#${res.attempt_id}).`);
      qc.invalidateQueries({ queryKey: ["metrics"] });
      qc.invalidateQueries({ queryKey: ["calls"] });
    },
    onError: (e: Error) => setCallMsg(e.message),
  });

  const liveCall = useMutation({
    mutationFn: async (id: number) => {
      const token = await apiFetch<{ client_token: string }>("/client-token");
      return apiFetch<{ ok: boolean; attempt_id?: number; error_message?: string; duplicate?: boolean }>(
        `/leads/${id}/call`,
        {
          method: "POST",
          body: JSON.stringify({
            client_token: token.client_token,
            confirm_paid: true,
            use_glm_test: useGlmTest,
          }),
        },
      );
    },
    onSuccess: (res) => {
      setCallMsg(
        res.ok
          ? res.duplicate
            ? "Duplicate click ignored — same client token."
            : `Live call dispatched (#${res.attempt_id})${useGlmTest ? " via GLM test agent" : ""}. Open Overview to watch Live calling.`
          : res.error_message || "Call rejected",
      );
      qc.invalidateQueries({ queryKey: ["calls"] });
      qc.invalidateQueries({ queryKey: ["metrics"] });
      qc.invalidateQueries({ queryKey: ["live-call"] });
      qc.invalidateQueries({ queryKey: ["leads"] });
      if (selected != null) qc.invalidateQueries({ queryKey: ["lead", selected] });
    },
    onError: (e: Error) => {
      const detail =
        e instanceof ApiError && typeof e.body === "object" && e.body && "detail" in e.body
          ? String((e.body as { detail: unknown }).detail)
          : e.message;
      setCallMsg(
        detail === "Internal Server Error"
          ? "Call failed on the server. Prefer lead #1 (+13026160922). Lead #2 uses the Retell from-number and cannot be dialed."
          : detail,
      );
    },
  });

  const endCall = useMutation({
    mutationFn: (id: number) =>
      apiFetch<{ ok: boolean; attempt_id?: number; error_message?: string }>(`/leads/${id}/end-call`, {
        method: "POST",
      }),
    onSuccess: (res) => {
      setCallMsg(
        res.ok
          ? `Call ended${res.attempt_id ? ` (#${res.attempt_id})` : ""}.`
          : res.error_message || "Could not end call.",
      );
      qc.invalidateQueries({ queryKey: ["calls"] });
      qc.invalidateQueries({ queryKey: ["live-call"] });
      qc.invalidateQueries({ queryKey: ["leads"] });
      if (selected != null) qc.invalidateQueries({ queryKey: ["lead", selected] });
    },
    onError: (e: Error) => setCallMsg(e.message),
  });

  const items = list.data?.items || [];
  const total = list.data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const selectedRow = items.find((l) => l.id === selected);
  const blockers = detail.data?.call_blockers || selectedRow?.call_blockers || [];
  const liveLabel = selectedRow?.live_status || "Idle";
  const canEndCall = Boolean(
    selected &&
      (["Queued", "Dialing", "Connected", "Transferring", "Failed"].includes(liveLabel) ||
        selectedRow?.live_call_id),
  );

  return (
    <>
      <Header
        title="Leads"
        lastUpdated={list.dataUpdatedAt ? new Date(list.dataUpdatedAt) : null}
        action={<Button onClick={() => setShowImport(true)}>Import CSV</Button>}
      />
      <main className="mx-auto grid w-full max-w-6xl gap-4 p-4 sm:p-6">
        <Card>
          <CardHeader title="Lead list" description={`${total} matching · import never starts calls`} />
          <div className="flex flex-wrap gap-2 border-b border-slate-100 p-3">
            <Input
              className="max-w-xs"
              placeholder="Search name, company, phone"
              value={q}
              onChange={(e) => {
                setPage(1);
                setQ(e.target.value);
              }}
              aria-label="Search leads"
            />
            <Select
              className="max-w-[180px]"
              value={status}
              onChange={(e) => {
                setPage(1);
                setStatus(e.target.value);
              }}
              aria-label="Status filter"
            >
              <option value="">All statuses</option>
              <option value="new">new</option>
              <option value="reviewed">reviewed</option>
              <option value="do_not_contact">do_not_contact</option>
            </Select>
          </div>
          {/* ~5 visible rows; remaining leads scroll inside the table pane */}
          <div className="max-h-[calc(2.75rem+5*3.4rem)] overflow-auto">
            <table className="table-compact min-w-full">
              <thead className="sticky top-0 z-10 bg-slate-50 shadow-sm">
                <tr>
                  <th>Name</th>
                  <th>Phone</th>
                  <th>Service</th>
                  <th>Timezone</th>
                  <th>Inquiry</th>
                  <th>Eligibility</th>
                  <th>Status</th>
                  <th>Live call</th>
                  <th>Call</th>
                </tr>
              </thead>
              <tbody>
                {items.map((lead) => (
                  <tr
                    key={lead.id}
                    className={`cursor-pointer hover:bg-slate-50 ${selected === lead.id ? "bg-teal-50/60" : ""}`}
                    onClick={() => {
                      setSelected(lead.id);
                      setCallMsg("");
                      window.requestAnimationFrame(() => {
                        document.getElementById("lead-call-actions")?.scrollIntoView({
                          behavior: "smooth",
                          block: "nearest",
                        });
                      });
                    }}
                  >
                    <td className="font-medium">{lead.name}</td>
                    <td className="whitespace-nowrap font-mono text-xs">{lead.phone_e164}</td>
                    <td>{serviceLabel(lead.service_needed)}</td>
                    <td className="text-xs text-slate-600">{lead.timezone_name || "—"}</td>
                    <td>
                      <Badge tone={lead.inquiry_confirmed ? "ok" : "neutral"}>
                        {lead.inquiry_confirmed ? "yes" : "no"}
                      </Badge>
                    </td>
                    <td>
                      {(lead.call_blockers || []).length ? (
                        <Badge tone="warn">blocked</Badge>
                      ) : (
                        <Badge tone="ok">ok</Badge>
                      )}
                    </td>
                    <td>
                      <Badge tone={lead.do_not_contact ? "danger" : "neutral"}>{lead.status}</Badge>
                    </td>
                    <td>
                      <Badge tone={liveTone(lead.live_status)}>{lead.live_status || "Idle"}</Badge>
                    </td>
                    <td>
                      <Button
                        variant="secondary"
                        className="px-2 py-1 text-xs"
                        onClick={(e) => {
                          e.stopPropagation();
                          setSelected(lead.id);
                          setCallMsg("");
                          document.getElementById("lead-call-actions")?.scrollIntoView({
                            behavior: "smooth",
                            block: "center",
                          });
                        }}
                      >
                        {(lead.call_blockers || []).length ? "View" : "Call"}
                      </Button>
                    </td>
                  </tr>
                ))}
                {items.length === 0 && !list.isLoading ? (
                  <tr>
                    <td colSpan={9}>
                      <EmptyState title="No leads match" description="Add one manually or import a CSV." />
                    </td>
                  </tr>
                ) : null}
              </tbody>
            </table>
          </div>
          <div className="flex items-center justify-between gap-2 border-t border-slate-100 px-3 py-2 text-xs text-slate-600">
            <span>
              Page {page} of {totalPages}
            </span>
            <div className="flex gap-2">
              <Button variant="secondary" disabled={page <= 1} onClick={() => setPage((p) => Math.max(1, p - 1))}>
                Previous
              </Button>
              <Button
                variant="secondary"
                disabled={page >= totalPages}
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              >
                Next
              </Button>
            </div>
          </div>
        </Card>

        <Card>
            <CardHeader
              title="Lead detail"
              description="Click a table row to open lead info, live call status, and conversation summary here"
            />
            <div id="lead-call-actions" className="space-y-3 p-4 text-sm">
              {!selected ? <p className="text-slate-500">Select a lead from the table to place a test call.</p> : null}
              {detail.isLoading && selected ? <p className="text-slate-500">Loading…</p> : null}
              {detail.isError ? <Alert tone="danger">{(detail.error as Error).message}</Alert> : null}
              {detail.data ? (
                <>
                  <div>
                    <div className="text-base font-semibold text-slate-900">{detail.data.name}</div>
                    <div className="font-mono text-xs text-slate-600">{detail.data.phone_e164}</div>
                    <div className="text-slate-500">{detail.data.company || "No company"}</div>
                  </div>
                  <div className="grid gap-1 text-xs text-slate-700 sm:grid-cols-2">
                    <div>Service: {serviceLabel(detail.data.service_needed)}</div>
                    <div>Permission: {detail.data.contact_permission}</div>
                    <div>Timezone: {detail.data.timezone_name || "—"}</div>
                    <div>Source: {detail.data.source}</div>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-xs text-slate-600">Inquiry confirmed:</span>
                    <Badge tone={detail.data.inquiry_confirmed ? "ok" : "neutral"}>
                      {detail.data.inquiry_confirmed ? "yes" : "no"}
                    </Badge>
                    <Button
                      variant="secondary"
                      disabled={setInquiry.isPending}
                      onClick={() =>
                        selected != null &&
                        setInquiry.mutate({
                          id: selected,
                          inquiry_confirmed: !detail.data.inquiry_confirmed,
                        })
                      }
                    >
                      Toggle
                    </Button>
                  </div>
                  {detail.data.notes ? (
                    <div className="rounded-md border border-slate-100 bg-slate-50 p-2 text-xs text-slate-700">
                      <div className="font-medium text-slate-800">Notes</div>
                      <p className="mt-1 whitespace-pre-wrap">{detail.data.notes}</p>
                    </div>
                  ) : (
                    <p className="text-xs text-slate-500">No notes on this lead.</p>
                  )}
                  {blockers.length ? (
                    <Alert tone="warn" title="Cannot call right now">
                      {blockers.join(" ")}
                    </Alert>
                  ) : (
                    <Alert tone="info">Eligibility is checked again on the server at call time.</Alert>
                  )}
                  {callMsg ? <Alert tone="ok">{callMsg}</Alert> : null}
                  <label className="flex items-start gap-2 text-xs text-slate-700">
                    <input
                      type="checkbox"
                      className="mt-0.5"
                      checked={useGlmTest}
                      disabled={!glmReady.data?.selectable_for_manual_calls}
                      onChange={(e) => setUseGlmTest(e.target.checked)}
                    />
                    <span>
                      Use GLM-5.3 FlashX test agent (manual only; production Amy stays default)
                      {!glmReady.data?.selectable_for_manual_calls ? (
                        <span className="mt-0.5 block text-slate-500">
                          Not selectable yet — set RETELL_GLM_TEST_AGENT_ID and see /api/v1/glm-live/readiness
                        </span>
                      ) : (
                        <span className="mt-0.5 block text-slate-500">
                          Model {glmReady.data.model_configured}
                        </span>
                      )}
                    </span>
                  </label>
                  <div className="flex flex-wrap gap-2 pt-1">
                    <Button
                      onClick={() => {
                        if (!selected) return;
                        if (
                          !window.confirm(
                            useGlmTest
                              ? "Place a live GLM test call? Uses the separate Custom LLM agent, allowlisted numbers only, paid Retell + GLM usage."
                              : "Place a live call? Requires DRY_RUN=false, allowlists, and paid Retell usage.",
                          )
                        ) {
                          return;
                        }
                        liveCall.mutate(selected);
                      }}
                      disabled={liveCall.isPending || blockers.length > 0}
                    >
                      {liveCall.isPending ? "Calling…" : "Call this lead"}
                    </Button>
                    <Button
                      variant="danger"
                      onClick={() => {
                        if (!selected) return;
                        if (
                          !window.confirm(
                            "End this call? In-progress calls are stopped in Retell. Uncertain attempts with no call id are released so you can dial again.",
                          )
                        ) {
                          return;
                        }
                        endCall.mutate(selected);
                      }}
                      disabled={endCall.isPending || !canEndCall}
                    >
                      {endCall.isPending ? "Ending…" : "End call"}
                    </Button>
                    <Button
                      variant="secondary"
                      onClick={() => selected && simulate.mutate(selected)}
                      disabled={simulate.isPending}
                    >
                      {simulate.isPending ? "Simulating…" : "Simulate call"}
                    </Button>
                    <Button
                      variant="danger"
                      disabled={markDnc.isPending}
                      onClick={() => selected && markDnc.mutate(selected)}
                    >
                      Mark do-not-contact
                    </Button>
                  </div>
                  <p className="text-[11px] text-slate-500">
                    Prefer lead #1 (+13026160922). Duplicate clicks reuse a one-time client token so accidental double
                    submits do not place two calls.
                  </p>
                  {selected ? <LeadLivePanel leadId={selected} /> : null}
                </>
              ) : null}
            </div>
          </Card>

          <Card>
            <CardHeader title="Add lead" description="Manual create never places a call" />
            <form
              className="space-y-3 p-4"
              onSubmit={(e: FormEvent) => {
                e.preventDefault();
                create.mutate();
              }}
            >
              <Field label="Customer name">
                <Input
                  value={form.name}
                  onChange={(e) => setForm({ ...form, name: e.target.value })}
                  required
                />
              </Field>
              <Field label="Phone" hint="E.164 preferred, e.g. +12015550123">
                <Input
                  value={form.phone}
                  onChange={(e) => setForm({ ...form, phone: e.target.value })}
                  required
                />
              </Field>
              <Field label="Company">
                <Input value={form.company} onChange={(e) => setForm({ ...form, company: e.target.value })} />
              </Field>
              <Field label="Service needed">
                <Select
                  value={form.service_needed}
                  onChange={(e) => setForm({ ...form, service_needed: e.target.value })}
                >
                  {SERVICE_OPTIONS.map((s) => (
                    <option key={s.value} value={s.value}>
                      {s.label}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label="Timezone">
                <Input
                  value={form.timezone_name}
                  onChange={(e) => setForm({ ...form, timezone_name: e.target.value })}
                />
              </Field>
              <Field label="Contact permission">
                <Select
                  value={form.contact_permission}
                  onChange={(e) => setForm({ ...form, contact_permission: e.target.value })}
                >
                  <option value="unknown">unknown</option>
                  <option value="granted">granted</option>
                  <option value="denied">denied</option>
                </Select>
              </Field>
              <label className="flex items-center gap-2 text-xs font-medium text-slate-600">
                <input
                  type="checkbox"
                  checked={form.inquiry_confirmed}
                  onChange={(e) => setForm({ ...form, inquiry_confirmed: e.target.checked })}
                />
                Confirmed prior inquiry (never infer from service alone)
              </label>
              <Field label="Notes">
                <TextArea
                  rows={2}
                  value={form.notes}
                  onChange={(e) => setForm({ ...form, notes: e.target.value })}
                />
              </Field>
              {error ? <Alert tone="danger">{error}</Alert> : null}
              <Button type="submit" disabled={create.isPending}>
                {create.isPending ? "Saving…" : "Save lead"}
              </Button>
            </form>
          </Card>
      </main>
      {showImport ? (
        <ImportWizard
          onClose={() => setShowImport(false)}
          onDone={() => {
            list.refetch();
            qc.invalidateQueries({ queryKey: ["metrics"] });
          }}
        />
      ) : null}
    </>
  );
}

function ImportWizard({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const [step, setStep] = useState(1);
  const [token, setToken] = useState("");
  const [headers, setHeaders] = useState<string[]>([]);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [preview, setPreview] = useState<{
    rows?: { line_number: number; errors: string[]; phone_e164?: string; duplicate?: boolean }[];
    valid_count?: number;
  } | null>(null);
  const [result, setResult] = useState<Record<string, number> | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const fields = useMemo(
    () => ["name", "phone", "company", "service_needed", "notes", "country", "timezone", "contact_permission"],
    [],
  );

  async function upload(file: File) {
    setErr("");
    setBusy(true);
    const fd = new FormData();
    fd.append("file", file);
    try {
      const res = await apiFetch<{ token: string; headers: string[]; suggested_mapping: Record<string, string> }>(
        "/imports/upload",
        { method: "POST", body: fd },
      );
      setToken(res.token);
      setHeaders(res.headers || []);
      setMapping(res.suggested_mapping || {});
      setStep(2);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Upload failed");
    } finally {
      setBusy(false);
    }
  }

  async function doPreview() {
    setBusy(true);
    setErr("");
    const body = new URLSearchParams();
    body.set("mapping_json", JSON.stringify(mapping));
    body.set("default_region", "US");
    try {
      const res = await fetch(`/api/proxy/imports/${token}/preview`, {
        method: "POST",
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
        body,
        credentials: "include",
      });
      const data = await res.json();
      if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Preview failed");
      setPreview(data);
      setStep(3);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Preview failed");
    } finally {
      setBusy(false);
    }
  }

  async function commit() {
    setBusy(true);
    setErr("");
    const body = new URLSearchParams({ duplicate_policy: "skip" });
    try {
      const res = await fetch(`/api/proxy/imports/${token}/commit`, {
        method: "POST",
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
        body,
        credentials: "include",
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Commit failed");
      setResult(data);
      setStep(4);
      onDone();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Commit failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
      <Card className="max-h-[90vh] w-full max-w-2xl overflow-auto">
        <CardHeader
          title="CSV import"
          description="Import never places calls. Duplicates are skipped on commit."
          action={
            <Button variant="ghost" onClick={onClose}>
              Close
            </Button>
          }
        />
        <div className="space-y-3 p-4 text-sm">
          <div className="flex gap-2 text-xs text-slate-500">
            <Badge tone={step === 1 ? "info" : "neutral"}>1 Upload</Badge>
            <Badge tone={step === 2 ? "info" : "neutral"}>2 Map</Badge>
            <Badge tone={step === 3 ? "info" : "neutral"}>3 Preview</Badge>
            <Badge tone={step === 4 ? "ok" : "neutral"}>4 Result</Badge>
          </div>
          {err ? <Alert tone="danger">{err}</Alert> : null}
          {step === 1 ? (
            <div className="space-y-2">
              <Input
                type="file"
                accept=".csv,text/csv"
                disabled={busy}
                onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])}
              />
              <p className="text-xs text-slate-500">Choose a CSV file. Mapping comes next.</p>
            </div>
          ) : null}
          {step === 2 ? (
            <div className="space-y-2">
              {fields.map((f) => (
                <label key={f} className="flex items-center justify-between gap-2 text-xs">
                  <span className="font-medium text-slate-700">{f}</span>
                  <Select
                    className="max-w-[220px]"
                    value={mapping[f] || ""}
                    onChange={(e) => setMapping({ ...mapping, [f]: e.target.value })}
                  >
                    <option value="">—</option>
                    {headers.map((h) => (
                      <option key={h} value={h}>
                        {h}
                      </option>
                    ))}
                  </Select>
                </label>
              ))}
              <Button onClick={doPreview} disabled={busy || !mapping.phone || !mapping.name}>
                {busy ? "Previewing…" : "Preview validation"}
              </Button>
            </div>
          ) : null}
          {step === 3 && preview ? (
            <div className="space-y-2">
              <Alert tone="info">Valid rows: {preview.valid_count ?? "—"}</Alert>
              <ul className="max-h-48 overflow-auto rounded border border-slate-100 p-2 text-xs">
                {(preview.rows || []).slice(0, 30).map((r) => (
                  <li key={r.line_number} className="border-b border-slate-50 py-1 last:border-0">
                    Line {r.line_number}:{" "}
                    {r.errors?.length
                      ? r.errors.join("; ")
                      : r.duplicate
                        ? `duplicate ${r.phone_e164}`
                        : r.phone_e164 || "ok"}
                  </li>
                ))}
              </ul>
              <Button onClick={commit} disabled={busy}>
                {busy ? "Importing…" : "Confirm import"}
              </Button>
            </div>
          ) : null}
          {step === 4 && result ? (
            <div className="space-y-2">
              <Alert tone="ok" title="Import finished">
                Created {result.created ?? 0} · skipped {result.skipped ?? 0} · errors {result.errors ?? 0}
              </Alert>
              <pre className="overflow-auto rounded bg-slate-50 p-3 text-xs">{JSON.stringify(result, null, 2)}</pre>
              <Button onClick={onClose}>Done</Button>
            </div>
          ) : null}
        </div>
      </Card>
    </div>
  );
}
