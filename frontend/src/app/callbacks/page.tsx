"use client";

import Link from "next/link";
import { useMemo } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Header } from "@/components/layout/header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Alert, EmptyState } from "@/components/ui/alert";
import { apiFetch } from "@/lib/api/client";
import { formatWhen } from "@/lib/utils";

type Callback = {
  id: number;
  lead_id: number;
  lead_name?: string;
  lead_phone?: string;
  call_attempt_id?: number | null;
  preferred_window: string;
  preferred_at?: string | null;
  timezone_name?: string | null;
  service_requested?: string;
  main_requirement?: string;
  conversation_summary?: string;
  status: string;
  notes?: string;
  created_at: string;
  needs_time?: boolean;
  overdue?: boolean;
  upcoming?: boolean;
  outcome_label?: string;
};

export default function CallbacksPage() {
  const qc = useQueryClient();
  const viewerTz = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const list = useQuery({
    queryKey: ["callbacks"],
    queryFn: () => apiFetch<Callback[]>("/callbacks"),
    refetchInterval: 15000,
  });
  const patch = useMutation({
    mutationFn: ({ id, status }: { id: number; status: string }) =>
      apiFetch(`/callbacks/${id}`, { method: "PATCH", body: JSON.stringify({ status }) }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["callbacks"] }),
  });

  const { upcoming, overdue, needsTime, other } = useMemo(() => {
    const rows = list.data || [];
    const active = (c: Callback) => c.status !== "completed" && c.status !== "cancelled";
    return {
      upcoming: rows.filter((c) => c.upcoming && active(c)),
      overdue: rows.filter((c) => c.overdue && active(c)),
      needsTime: rows.filter(
        (c) => active(c) && (c.needs_time || !c.preferred_at) && !c.upcoming && !c.overdue,
      ),
      other: rows.filter((c) => {
        if (c.upcoming || c.overdue) return false;
        if (active(c) && (c.needs_time || !c.preferred_at)) return false;
        return true;
      }),
    };
  }, [list.data]);

  function section(title: string, rows: Callback[], empty: string) {
    return (
      <Card>
        <CardHeader title={title} description={`${rows.length} request(s)`} />
        <ul className="divide-y divide-slate-100 text-sm">
          {rows.map((c) => (
            <li key={c.id} className="space-y-2 px-4 py-3">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0 space-y-1">
                  <div className="font-medium text-slate-900">
                    {c.lead_name || `Lead #${c.lead_id}`}
                    {c.lead_phone ? (
                      <span className="ml-2 font-mono text-xs font-normal text-slate-600">{c.lead_phone}</span>
                    ) : null}
                  </div>
                  <div className="text-xs text-teal-900">{c.outcome_label || "Interested — callback requested"}</div>
                  <div>{c.preferred_window}</div>
                  {c.preferred_at ? (
                    <div className="text-xs text-slate-600">
                      Customer-local: {formatWhen(c.preferred_at, c.timezone_name || undefined)}
                      {c.timezone_name ? ` (${c.timezone_name})` : ""}
                      <br />
                      Operator-local ({viewerTz}): {formatWhen(c.preferred_at, viewerTz)}
                    </div>
                  ) : (
                    <div className="text-xs text-slate-500">
                      No exact datetime stored — window text only. Customer tz: {c.timezone_name || "unspecified"}
                    </div>
                  )}
                  <div className="text-xs text-slate-600">
                    Service: {(c.service_requested || "—").replaceAll("_", " ")}
                    {c.main_requirement ? ` · Need: ${c.main_requirement}` : ""}
                  </div>
                  {c.conversation_summary ? (
                    <p className="text-xs text-slate-600 line-clamp-3">{c.conversation_summary}</p>
                  ) : (
                    <Badge tone="warn">Summary processing</Badge>
                  )}
                  <div className="flex flex-wrap gap-3 text-xs">
                    <Link className="text-teal-800 underline" href="/leads">
                      Lead #{c.lead_id}
                    </Link>
                    {c.call_attempt_id ? (
                      <Link className="text-teal-800 underline" href={`/calls/${c.call_attempt_id}`}>
                        Call #{c.call_attempt_id}
                      </Link>
                    ) : null}
                  </div>
                </div>
                <Badge tone={c.overdue ? "danger" : c.upcoming ? "ok" : "neutral"}>{c.status}</Badge>
              </div>
              <div className="flex flex-wrap gap-2">
                {["completed", "rescheduled", "cancelled", "reviewed", "assigned"].map((s) => (
                  <Button
                    key={s}
                    variant="secondary"
                    disabled={patch.isPending || c.status === s}
                    onClick={() => patch.mutate({ id: c.id, status: s })}
                  >
                    Mark {s}
                  </Button>
                ))}
              </div>
            </li>
          ))}
          {!list.isLoading && rows.length === 0 ? (
            <li className="px-4 py-8">
              <EmptyState title={empty} />
            </li>
          ) : null}
        </ul>
      </Card>
    );
  }

  return (
    <>
      <Header title="Callbacks" />
      <main className="space-y-4 p-4 sm:p-6">
        <Card className="p-4 text-sm text-slate-700">
          These are <strong>callback requests</strong> for the sales team — not confirmed calendar bookings and not
          automatic redials. Calendly remains unconnected. Viewer timezone: <code>{viewerTz}</code>.
        </Card>
        {list.isError ? <Alert tone="danger">Could not load callbacks.</Alert> : null}
        {section("Overdue", overdue, "No overdue callbacks.")}
        {section("Upcoming", upcoming, "No upcoming callbacks with a confirmed datetime.")}
        {section(
          "Needs day/time",
          needsTime,
          "No callback requests missing a confirmed day/time.",
        )}
        {section("Other", other, "No other callback requests.")}
      </main>
    </>
  );
}
