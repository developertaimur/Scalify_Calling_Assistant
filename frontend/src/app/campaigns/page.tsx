"use client";

import Link from "next/link";
import { FormEvent, useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Header } from "@/components/layout/header";
import { Badge } from "@/components/ui/badge";
import { Button, ButtonLink } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Alert, EmptyState } from "@/components/ui/alert";
import { Field, Input } from "@/components/ui/input";
import { apiFetch } from "@/lib/api/client";
import { campaignStatusTone } from "@/lib/status";

type Campaign = {
  id: number;
  name: string;
  status: string;
  timezone_name: string;
  daily_limit: number;
  attempt_limit: number;
  calling_hours_start?: number;
  calling_hours_end?: number;
};

type Lead = {
  id: number;
  name: string;
  phone_e164: string;
  company?: string;
  service_needed?: string;
  do_not_contact: boolean;
  status: string;
};

type CampaignDetail = {
  leads: { lead_id: number; state: string }[];
};

export default function CampaignsPage() {
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [timezone, setTimezone] = useState("America/New_York");
  const [hoursStart, setHoursStart] = useState(9);
  const [hoursEnd, setHoursEnd] = useState(17);
  const [dailyLimit, setDailyLimit] = useState(20);
  const [attemptLimit, setAttemptLimit] = useState(1);
  const [batchSize, setBatchSize] = useState(20);
  const [batchStart, setBatchStart] = useState(1); // 1-based position in eligible list
  const [selectedLeads, setSelectedLeads] = useState<number[]>([]);
  const [error, setError] = useState("");
  const [showCreate, setShowCreate] = useState(false);
  const [leadFilter, setLeadFilter] = useState("");

  useEffect(() => {
    if (typeof window !== "undefined" && new URLSearchParams(window.location.search).get("new") === "1") {
      setShowCreate(true);
    }
  }, []);

  const list = useQuery({
    queryKey: ["campaigns"],
    queryFn: () => apiFetch<Campaign[]>("/campaigns"),
  });
  const leads = useQuery({
    queryKey: ["leads-for-campaign"],
    queryFn: () => apiFetch<{ items: Lead[]; total: number }>("/search/leads?page=1&page_size=100"),
    enabled: showCreate,
  });

  // Leads already attached to any non-stopped campaign (best-effort for "next unused").
  const usedLeadIds = useQuery({
    queryKey: ["campaign-used-leads", list.data?.map((c) => c.id).join(",") || ""],
    enabled: showCreate && (list.data?.length || 0) > 0,
    queryFn: async () => {
      const active = (list.data || []).filter((c) => c.status !== "stopped" && c.status !== "completed");
      const used = new Set<number>();
      await Promise.all(
        active.slice(0, 20).map(async (c) => {
          try {
            const d = await apiFetch<CampaignDetail>(`/campaigns/${c.id}`);
            (d.leads || []).forEach((row) => used.add(row.lead_id));
          } catch {
            /* ignore individual failures */
          }
        }),
      );
      return [...used];
    },
  });

  const eligible = useMemo(() => {
    const rows = (leads.data?.items || [])
      .filter((l) => !l.do_not_contact && l.status !== "do_not_contact")
      .slice()
      .sort((a, b) => a.id - b.id);
    const q = leadFilter.trim().toLowerCase();
    if (!q) return rows;
    return rows.filter(
      (l) =>
        l.name.toLowerCase().includes(q) ||
        l.phone_e164.includes(q) ||
        String(l.id).includes(q) ||
        (l.company || "").toLowerCase().includes(q),
    );
  }, [leads.data, leadFilter]);

  const unusedEligible = useMemo(() => {
    const used = new Set(usedLeadIds.data || []);
    return eligible.filter((l) => !used.has(l.id));
  }, [eligible, usedLeadIds.data]);

  const create = useMutation({
    mutationFn: () =>
      apiFetch<Campaign>("/campaigns", {
        method: "POST",
        body: JSON.stringify({
          name,
          timezone_name: timezone,
          calling_hours_start: hoursStart,
          calling_hours_end: hoursEnd,
          daily_limit: dailyLimit,
          attempt_limit: attemptLimit,
          lead_ids: selectedLeads,
        }),
      }),
    onSuccess: (c) => {
      qc.invalidateQueries({ queryKey: ["campaigns"] });
      window.location.href = `/campaigns/${c.id}`;
    },
    onError: (e: Error) => setError(e.message),
  });

  function toggleLead(id: number) {
    setSelectedLeads((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  }

  function selectBatchFrom(listRows: Lead[], start1: number, size: number) {
    const start = Math.max(0, start1 - 1);
    const slice = listRows.slice(start, start + Math.max(1, size));
    setSelectedLeads(slice.map((l) => l.id));
    setBatchStart(start1);
    setBatchSize(size);
    setDailyLimit(size);
    if (!name.trim()) {
      const end = start + slice.length;
      setName(`Batch ${start1}–${end} · ${new Date().toLocaleDateString()}`);
    }
  }

  function selectThisBatch() {
    selectBatchFrom(eligible, batchStart, batchSize);
  }

  function selectNextUnused() {
    const size = Math.max(1, batchSize);
    const slice = unusedEligible.slice(0, size);
    setSelectedLeads(slice.map((l) => l.id));
    setDailyLimit(size);
    if (slice.length) {
      const firstPos = eligible.findIndex((l) => l.id === slice[0].id) + 1;
      setBatchStart(Math.max(1, firstPos));
      if (!name.trim()) {
        setName(`Next ${slice.length} unused · ${new Date().toLocaleDateString()}`);
      }
    }
  }

  const selectedSet = useMemo(() => new Set(selectedLeads), [selectedLeads]);
  const batchEnd = Math.min(eligible.length, Math.max(0, batchStart - 1) + Math.max(1, batchSize));

  return (
    <>
      <Header
        title="Campaigns"
        action={
          <div className="flex flex-wrap gap-2">
            <ButtonLink href="/leads?import=1" variant="secondary">
              Import CSV
            </ButtonLink>
            <Button onClick={() => setShowCreate((v) => !v)}>{showCreate ? "Hide form" : "Create campaign"}</Button>
          </div>
        }
      />
      <main className="space-y-4 p-4 sm:p-6">
        <Card className="p-4 text-sm text-slate-700">
          <p className="font-medium text-slate-900">How daily batches work</p>
          <ol className="mt-2 list-decimal space-y-1 pl-5 text-xs text-slate-600">
            <li>
              Import your list once as <strong>CSV</strong> on Leads (Google Sheets sync is not connected yet).
            </li>
            <li>
              Create a campaign for today’s slice — e.g. positions <strong>1–20</strong>.
            </li>
            <li>
              Tomorrow, create another campaign (or use <strong>Next unused batch</strong>) for <strong>21+</strong>.
            </li>
          </ol>
          <p className="mt-2 text-xs text-slate-500">
            Selecting leads never places calls. Start is still blocked while <code>DRY_RUN=true</code>.
          </p>
        </Card>

        {showCreate ? (
          <Card>
            <CardHeader
              title="Create campaign"
              description="Pick a named batch of leads, then start when preflight is ready."
            />
            <form
              className="grid gap-4 p-4 lg:grid-cols-[1fr_1.1fr]"
              onSubmit={(e: FormEvent) => {
                e.preventDefault();
                if (!selectedLeads.length) {
                  setError("Select at least one lead for this batch.");
                  return;
                }
                create.mutate();
              }}
            >
              <div className="space-y-3">
                <Field label="Campaign name">
                  <Input
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="e.g. Batch 1–20 · Nov 3"
                    required
                  />
                </Field>
                <div className="grid gap-3 sm:grid-cols-2">
                  <Field label="Timezone">
                    <Input value={timezone} onChange={(e) => setTimezone(e.target.value)} />
                  </Field>
                  <Field label="Attempts per lead">
                    <Input
                      type="number"
                      min={1}
                      value={attemptLimit}
                      onChange={(e) => setAttemptLimit(Number(e.target.value))}
                    />
                  </Field>
                  <Field label="Calling hours start">
                    <Input
                      type="number"
                      min={0}
                      max={23}
                      value={hoursStart}
                      onChange={(e) => setHoursStart(Number(e.target.value))}
                    />
                  </Field>
                  <Field label="Calling hours end">
                    <Input
                      type="number"
                      min={0}
                      max={23}
                      value={hoursEnd}
                      onChange={(e) => setHoursEnd(Number(e.target.value))}
                    />
                  </Field>
                </div>
                <Field
                  label="Daily call limit"
                  hint="Caps how many dials this campaign may queue per day. Match it to your batch size."
                >
                  <Input
                    type="number"
                    min={1}
                    value={dailyLimit}
                    onChange={(e) => setDailyLimit(Number(e.target.value))}
                  />
                </Field>
                <Alert tone="info">
                  Google Sheets is not selectable here yet. Use CSV import, then batch by position in the lead list
                  (sorted by lead ID).
                </Alert>
              </div>

              <div className="space-y-3 rounded-lg border border-slate-200 bg-slate-50/60 p-3">
                <div>
                  <div className="text-sm font-semibold text-slate-900">Lead batch</div>
                  <p className="mt-0.5 text-xs text-slate-500">
                    {eligible.length} eligible leads loaded
                    {leads.data?.total && leads.data.total > eligible.length
                      ? ` (showing first page of ${leads.data.total})`
                      : ""}
                    . Unused in active campaigns: {unusedEligible.length}.
                  </p>
                </div>

                <div className="grid grid-cols-2 gap-2">
                  <Field label="Start at position">
                    <Input
                      type="number"
                      min={1}
                      max={Math.max(1, eligible.length)}
                      value={batchStart}
                      onChange={(e) => setBatchStart(Math.max(1, Number(e.target.value) || 1))}
                    />
                  </Field>
                  <Field label="Batch size">
                    <Input
                      type="number"
                      min={1}
                      max={100}
                      value={batchSize}
                      onChange={(e) => setBatchSize(Math.max(1, Number(e.target.value) || 1))}
                    />
                  </Field>
                </div>
                <p className="text-[11px] text-slate-600">
                  Preview range: positions <strong>{batchStart}</strong>–<strong>{Math.max(batchStart, batchEnd)}</strong>{" "}
                  of {eligible.length}
                </p>
                <div className="flex flex-wrap gap-2">
                  <Button
                    type="button"
                    onClick={selectThisBatch}
                    disabled={!eligible.length}
                    title={!eligible.length ? "No eligible leads loaded yet" : undefined}
                  >
                    Select this batch
                  </Button>
                  <Button
                    type="button"
                    variant="secondary"
                    onClick={selectNextUnused}
                    disabled={!unusedEligible.length}
                    title={!unusedEligible.length ? "No unused eligible leads" : undefined}
                  >
                    Next unused batch
                  </Button>
                  <Button type="button" variant="ghost" onClick={() => setSelectedLeads([])}>
                    Clear
                  </Button>
                </div>

                <Field label="Filter leads">
                  <Input
                    value={leadFilter}
                    onChange={(e) => setLeadFilter(e.target.value)}
                    placeholder="Search name, phone, ID…"
                  />
                </Field>

                <div className="max-h-64 overflow-auto rounded-md border border-slate-200 bg-white">
                  {eligible.map((l, index) => {
                    const pos = index + 1;
                    const inRange = pos >= batchStart && pos < batchStart + batchSize;
                    return (
                      <label
                        key={l.id}
                        className={`flex cursor-pointer items-center gap-2 border-b border-slate-50 px-3 py-2 text-sm last:border-0 hover:bg-slate-50 ${
                          selectedSet.has(l.id) ? "bg-teal-50/70" : inRange ? "bg-amber-50/40" : ""
                        }`}
                      >
                        <input
                          type="checkbox"
                          checked={selectedSet.has(l.id)}
                          onChange={() => toggleLead(l.id)}
                        />
                        <span className="w-8 shrink-0 text-[11px] tabular-nums text-slate-400">#{pos}</span>
                        <span className="min-w-0 flex-1">
                          <span className="font-medium text-slate-900">{l.name}</span>
                          <span className="mt-0.5 block font-mono text-[11px] text-slate-500">
                            ID {l.id} · {l.phone_e164}
                          </span>
                        </span>
                        {(usedLeadIds.data || []).includes(l.id) ? (
                          <Badge tone="neutral">in campaign</Badge>
                        ) : null}
                      </label>
                    );
                  })}
                  {!leads.isLoading && eligible.length === 0 ? (
                    <EmptyState
                      title="No eligible leads"
                      description="Import a CSV on the Leads page first."
                      action={
                        <ButtonLink href="/leads?import=1" variant="secondary">
                          Import CSV
                        </ButtonLink>
                      }
                    />
                  ) : null}
                </div>
                <p className="text-xs font-medium text-teal-900">{selectedLeads.length} lead(s) selected for this campaign</p>
              </div>

              {error ? <Alert tone="danger" className="lg:col-span-2">{error}</Alert> : null}
              <div className="lg:col-span-2 flex flex-wrap items-center gap-3">
                <Button
                  type="submit"
                  disabled={create.isPending || !name.trim() || !selectedLeads.length}
                  title={
                    !name.trim()
                      ? "Enter a campaign name"
                      : !selectedLeads.length
                        ? "Select at least one lead"
                        : undefined
                  }
                >
                  {create.isPending ? "Creating…" : "Create campaign with this batch"}
                </Button>
                <span className="text-xs text-slate-500">You can add more leads later from the campaign detail page.</span>
              </div>
            </form>
          </Card>
        ) : null}

        <Card>
          <CardHeader title="All campaigns" description="Open a campaign to start, pause, or attach the next batch." />
          <ul className="divide-y divide-slate-100 text-sm">
            {(list.data || []).map((c) => (
              <li key={c.id} className="flex items-center justify-between gap-3 px-4 py-3">
                <div>
                  <Link href={`/campaigns/${c.id}`} className="font-medium text-teal-800 hover:underline">
                    {c.name}
                  </Link>
                  <div className="text-xs text-slate-500">
                    {c.timezone_name} · daily limit {c.daily_limit} · attempts/lead {c.attempt_limit}
                    {c.calling_hours_start != null ? ` · hours ${c.calling_hours_start}–${c.calling_hours_end}` : ""}
                  </div>
                </div>
                <Badge tone={campaignStatusTone(c.status)}>{c.status}</Badge>
              </li>
            ))}
            {!list.isLoading && (list.data || []).length === 0 ? (
              <li>
                <EmptyState
                  title="No campaigns yet"
                  description="Import leads, then create a batch campaign (e.g. first 20)."
                  action={
                    <Button onClick={() => setShowCreate(true)}>Create campaign</Button>
                  }
                />
              </li>
            ) : null}
          </ul>
        </Card>
      </main>
    </>
  );
}
