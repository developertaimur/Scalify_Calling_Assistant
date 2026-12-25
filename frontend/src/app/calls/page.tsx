"use client";

import Link from "next/link";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Header } from "@/components/layout/header";
import { Badge } from "@/components/ui/badge";
import { Card, CardHeader } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/alert";
import { Input, Select } from "@/components/ui/input";
import { apiFetch } from "@/lib/api/client";
import { usePollInterval } from "@/hooks/use-poll";
import { formatWhen } from "@/lib/utils";
import { callModeTone, smsStatusTone } from "@/lib/status";

type CallRow = {
  id: number;
  lead_name?: string;
  mode: string;
  technical_status: string;
  interest_outcome: string;
  transfer_status: string;
  service_requested?: string;
  disconnection_reason?: string | null;
  voicemail_detected?: boolean;
  voicemail_left?: boolean;
  follow_up_sms_status?: string | null;
  analysis_state?: string;
  created_at: string;
  duration_ms?: number | null;
};

export default function CallsPage() {
  const [mode, setMode] = useState("");
  const [q, setQ] = useState("");
  const interval = usePollInterval(10000);
  const list = useQuery({
    queryKey: ["calls", mode, q],
    queryFn: () =>
      apiFetch<{ items: CallRow[] }>(
        `/search/calls?mode=${encodeURIComponent(mode)}&q=${encodeURIComponent(q)}&page=1&page_size=50`,
      ),
    refetchInterval: interval,
  });

  return (
    <>
      <Header title="Calls" lastUpdated={list.dataUpdatedAt ? new Date(list.dataUpdatedAt) : null} />
      <main className="p-4 sm:p-6">
        <Card>
          <CardHeader title="Call history" description="Voicemail detected ≠ voicemail left. SMS status is from related follow-up." />
          <div className="flex flex-wrap gap-2 border-b border-slate-100 p-3">
            <Input
              className="max-w-xs"
              placeholder="Search"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              aria-label="Search calls"
            />
            <Select className="max-w-[160px]" value={mode} onChange={(e) => setMode(e.target.value)} aria-label="Mode filter">
              <option value="">All modes</option>
              <option value="simulation">simulation</option>
              <option value="live">live</option>
            </Select>
          </div>
          <div className="overflow-x-auto">
            <table className="table-compact min-w-full">
              <thead className="bg-slate-50">
                <tr>
                  <th>Customer</th>
                  <th>When</th>
                  <th>Mode</th>
                  <th>Status</th>
                  <th>Duration</th>
                  <th>Outcome</th>
                  <th>Voicemail</th>
                  <th>SMS</th>
                </tr>
              </thead>
              <tbody>
                {(list.data?.items || []).map((c) => (
                  <tr key={c.id} className="hover:bg-slate-50">
                    <td>
                      <Link className="font-medium text-teal-800 hover:underline" href={`/calls/${c.id}`}>
                        {c.lead_name || `#${c.id}`}
                      </Link>
                      {c.service_requested ? (
                        <div className="text-[11px] text-slate-500">{c.service_requested.replaceAll("_", " ")}</div>
                      ) : null}
                    </td>
                    <td className="whitespace-nowrap text-xs">{formatWhen(c.created_at)}</td>
                    <td>
                      <Badge tone={callModeTone(c.mode)}>{c.mode}</Badge>
                    </td>
                    <td className="text-xs">
                      {c.technical_status}
                      {c.analysis_state === "pending" ? (
                        <div className="text-amber-800">Analysis pending</div>
                      ) : null}
                    </td>
                    <td className="tabular-nums text-xs">
                      {c.duration_ms != null ? `${Math.round(c.duration_ms / 1000)}s` : "—"}
                    </td>
                    <td className="text-xs">{c.interest_outcome}</td>
                    <td className="text-xs">
                      {c.voicemail_detected ? (
                        <Badge tone={c.voicemail_left ? "ok" : "warn"}>
                          {c.voicemail_left ? "left" : "detected"}
                        </Badge>
                      ) : c.disconnection_reason === "dial_no_answer" ? (
                        <span className="text-slate-500">no answer</span>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td className="text-xs">
                      {c.follow_up_sms_status ? (
                        <Badge tone={smsStatusTone(c.follow_up_sms_status)}>{c.follow_up_sms_status}</Badge>
                      ) : (
                        "—"
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {(list.data?.items || []).length === 0 && !list.isLoading ? (
            <EmptyState title="No calls found" description="Simulate from Leads or run a live allowlisted test." />
          ) : null}
        </Card>
      </main>
    </>
  );
}
