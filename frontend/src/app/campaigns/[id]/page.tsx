"use client";

import { useParams } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { FormEvent, useState } from "react";
import { Header } from "@/components/layout/header";
import { Badge } from "@/components/ui/badge";
import { Button, ButtonLink } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Alert } from "@/components/ui/alert";
import { Input } from "@/components/ui/input";
import { apiFetch } from "@/lib/api/client";
import { campaignStatusTone } from "@/lib/status";

type Detail = {
  campaign: {
    id: number;
    name: string;
    status: string;
    timezone_name: string;
    daily_limit: number;
    attempt_limit: number;
    calling_hours_start?: number;
    calling_hours_end?: number;
  };
  leads: { lead_id: number; state: string }[];
  counts: Record<string, number>;
};

type Preflight = {
  dry_run: boolean;
  can_start: boolean;
  start_blocked_reason: string;
  eligible_count: number;
  blocked_count: number;
  from_number_masked: string;
  transfer_destination_masked: string;
  blocked: { lead_id: number; name?: string; reasons: string[] }[];
};

type Lead = { id: number; name: string; phone_e164: string; do_not_contact: boolean };

export default function CampaignDetailPage() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const qc = useQueryClient();
  const [message, setMessage] = useState("");
  const [pending, setPending] = useState(false);
  const [addIds, setAddIds] = useState("");
  const [addBatchSize, setAddBatchSize] = useState(20);
  const detail = useQuery({
    queryKey: ["campaign", id],
    queryFn: () => apiFetch<Detail>(`/campaigns/${id}`),
  });
  const preflight = useQuery({
    queryKey: ["preflight", id],
    queryFn: () => apiFetch<Preflight>(`/campaigns/${id}/preflight`),
  });
  const leads = useQuery({
    queryKey: ["leads-pick"],
    queryFn: () => apiFetch<{ items: Lead[] }>("/search/leads?page=1&page_size=100"),
  });

  async function action(path: string, confirmLive = false) {
    if (pending) return;
    if (confirmLive && !window.confirm("Confirm live campaign start? This can place real calls when DRY_RUN is false.")) {
      return;
    }
    setPending(true);
    setMessage("");
    try {
      const res = await apiFetch<{ ok: boolean; status: string; message: string }>(`/campaigns/${id}/${path}`, {
        method: "POST",
      });
      setMessage(res.message || res.status);
      await qc.invalidateQueries({ queryKey: ["campaign", id] });
      await qc.invalidateQueries({ queryKey: ["preflight", id] });
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "Action failed");
    } finally {
      setPending(false);
    }
  }

  async function addLeads(e: FormEvent) {
    e.preventDefault();
    if (pending) return;
    const ids = addIds
      .split(/[,\s]+/)
      .map((x) => Number(x.trim()))
      .filter((n) => Number.isFinite(n) && n > 0);
    if (!ids.length) {
      setMessage("Enter one or more lead IDs.");
      return;
    }
    setPending(true);
    setMessage("");
    try {
      await apiFetch(`/campaigns/${id}`, {
        method: "PATCH",
        body: JSON.stringify({ add_lead_ids: ids }),
      });
      setAddIds("");
      setMessage(`Added ${ids.length} lead(s).`);
      await qc.invalidateQueries({ queryKey: ["campaign", id] });
      await qc.invalidateQueries({ queryKey: ["preflight", id] });
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "Could not add leads");
    } finally {
      setPending(false);
    }
  }

  const c = detail.data?.campaign;
  const p = preflight.data;
  const attached = new Set((detail.data?.leads || []).map((l) => l.lead_id));

  return (
    <>
      <Header
        title={c?.name || "Campaign"}
        action={
          <ButtonLink href="/campaigns" variant="secondary">
            Back
          </ButtonLink>
        }
      />
      <main className="space-y-4 p-4 sm:p-6">
        {c ? (
          <Card className="p-4 text-sm">
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone={campaignStatusTone(c.status)}>{c.status}</Badge>
              <span>{c.timezone_name}</span>
              <span>
                Hours {c.calling_hours_start ?? 9}–{c.calling_hours_end ?? 17}
              </span>
              <span>Daily limit {c.daily_limit}</span>
              <span>Attempt limit {c.attempt_limit}</span>
            </div>
            <div className="mt-4 grid gap-2 text-xs text-slate-600 sm:grid-cols-2">
              <p>
                <strong>Start</strong> — begin dialing eligible leads (blocked while DRY_RUN unless backend allows).
              </p>
              <p>
                <strong>Pause</strong> — no new calls; in-progress calls may finish.
              </p>
              <p>
                <strong>Resume</strong> — continue a paused campaign.
              </p>
              <p>
                <strong>Stop</strong> — cancels undispatched work. Does <em>not</em> hang up active calls unless the
                backend separately supports that (it currently does not claim to).
              </p>
            </div>
            <div className="mt-3 flex flex-wrap gap-2">
              <Button disabled={pending || !p?.can_start} onClick={() => action("start", true)}>
                Start
              </Button>
              <Button variant="secondary" disabled={pending} onClick={() => action("pause")}>
                Pause
              </Button>
              <Button variant="secondary" disabled={pending} onClick={() => action("resume")}>
                Resume
              </Button>
              <Button
                variant="danger"
                disabled={pending}
                onClick={() => {
                  if (window.confirm("Stop campaign and cancel undispatched jobs? Active calls are not force-hung-up.")) {
                    action("stop");
                  }
                }}
              >
                Stop
              </Button>
            </div>
            {message ? (
              <Alert tone={message.toLowerCase().includes("fail") || message.toLowerCase().includes("block") ? "warn" : "ok"} className="mt-3">
                {message}
              </Alert>
            ) : null}
          </Card>
        ) : null}

        <Card>
          <CardHeader title="Preflight" description="Server-side eligibility — frontend cannot bypass DRY_RUN" />
          <div className="space-y-2 p-4 text-sm">
            {!p ? <p className="text-slate-500">Loading…</p> : null}
            {p ? (
              <>
                <div>
                  Mode:{" "}
                  <Badge tone={p.dry_run ? "info" : "warn"}>{p.dry_run ? "Simulation (DRY_RUN)" : "Live test"}</Badge>
                </div>
                <div>Eligible: {p.eligible_count}</div>
                <div>Blocked: {p.blocked_count}</div>
                <div>From number: {p.from_number_masked || "Not configured"}</div>
                <div>Transfer destination: {p.transfer_destination_masked || "Not configured"}</div>
                {!p.can_start ? (
                  <Alert tone="warn">{p.start_blocked_reason}</Alert>
                ) : (
                  <Alert tone="ok">Ready to start (backend gates still apply).</Alert>
                )}
                {p.blocked.slice(0, 10).map((b) => (
                  <div key={b.lead_id} className="text-xs text-slate-600">
                    Lead {b.name || b.lead_id}: {(b.reasons || []).join(" ")}
                  </div>
                ))}
              </>
            ) : null}
          </div>
        </Card>

        <Card>
          <CardHeader
            title="Add next batch"
            description="Attach more leads for tomorrow’s slice. Does not start calls. Google Sheets sync is not available yet — use imported leads."
          />
          <div className="space-y-3 p-4">
            <div className="flex flex-wrap items-end gap-2">
              <label className="text-xs font-medium text-slate-600">
                Batch size
                <Input
                  className="mt-1 w-28"
                  type="number"
                  min={1}
                  max={100}
                  value={addBatchSize}
                  onChange={(e) => setAddBatchSize(Math.max(1, Number(e.target.value) || 1))}
                />
              </label>
              <Button
                type="button"
                disabled={pending}
                onClick={async () => {
                  const available = (leads.data?.items || [])
                    .filter((l) => !l.do_not_contact && !attached.has(l.id))
                    .slice()
                    .sort((a, b) => a.id - b.id)
                    .slice(0, addBatchSize)
                    .map((l) => l.id);
                  if (!available.length) {
                    setMessage("No unused leads left to add.");
                    return;
                  }
                  setPending(true);
                  setMessage("");
                  try {
                    await apiFetch(`/campaigns/${id}`, {
                      method: "PATCH",
                      body: JSON.stringify({ add_lead_ids: available }),
                    });
                    setMessage(`Added next ${available.length} unused lead(s).`);
                    await qc.invalidateQueries({ queryKey: ["campaign", id] });
                    await qc.invalidateQueries({ queryKey: ["preflight", id] });
                  } catch (err) {
                    setMessage(err instanceof Error ? err.message : "Could not add batch");
                  } finally {
                    setPending(false);
                  }
                }}
              >
                Add next unused batch
              </Button>
            </div>
            <form className="flex flex-wrap gap-2 border-t border-slate-100 pt-3" onSubmit={addLeads}>
              <Input
                className="min-w-[220px] flex-1"
                placeholder="Or paste lead IDs, e.g. 21, 22, 23"
                value={addIds}
                onChange={(e) => setAddIds(e.target.value)}
              />
              <Button type="submit" variant="secondary" disabled={pending}>
                Add by ID
              </Button>
            </form>
            <p className="text-xs text-slate-500">
              Next unused preview:{" "}
              {(leads.data?.items || [])
                .filter((l) => !l.do_not_contact && !attached.has(l.id))
                .slice()
                .sort((a, b) => a.id - b.id)
                .slice(0, addBatchSize)
                .map((l) => `#${l.id} ${l.name}`)
                .join(" · ") || "none"}
            </p>
          </div>
        </Card>

        <Card>
          <CardHeader title="Campaign leads & progress" />
          <ul className="divide-y divide-slate-100 text-sm">
            {(detail.data?.leads || []).map((row) => (
              <li key={row.lead_id} className="flex justify-between px-4 py-2">
                <span>Lead #{row.lead_id}</span>
                <Badge>{row.state}</Badge>
              </li>
            ))}
            {(detail.data?.leads || []).length === 0 ? (
              <li className="px-4 py-6 text-center text-slate-500">No leads attached yet.</li>
            ) : null}
          </ul>
          {detail.data?.counts ? (
            <div className="border-t border-slate-100 px-4 py-3 text-xs text-slate-600">
              Progress: queued {detail.data.counts.queued ?? 0} · skipped {detail.data.counts.skipped ?? 0} · cancelled{" "}
              {detail.data.counts.cancelled ?? 0} · total {detail.data.counts.total ?? 0}
            </div>
          ) : null}
        </Card>
      </main>
    </>
  );
}
