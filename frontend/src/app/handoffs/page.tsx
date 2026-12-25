"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Header } from "@/components/layout/header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { apiFetch } from "@/lib/api/client";
import { usePollInterval } from "@/hooks/use-poll";
import { formatWhen } from "@/lib/utils";

type Handoff = {
  id: number;
  customer_name: string;
  service_requested: string;
  main_need: string;
  requirements: string;
  questions: string;
  transfer_permission: boolean;
  destination: string;
  call_attempt_id?: number | null;
  reviewed_at?: string | null;
  created_at: string;
};

const SEEN_KEY = "scalify_handoff_seen_ids";

export default function HandoffsPage() {
  const qc = useQueryClient();
  const [soundEnabled, setSoundEnabled] = useState(false);
  const [flash, setFlash] = useState<string | null>(null);
  const seen = useRef<Set<number>>(new Set());
  const interval = usePollInterval(8000);

  useEffect(() => {
    try {
      const raw = localStorage.getItem(SEEN_KEY);
      if (raw) seen.current = new Set(JSON.parse(raw) as number[]);
    } catch {
      /* ignore */
    }
  }, []);

  const list = useQuery({
    queryKey: ["handoffs"],
    queryFn: () => apiFetch<Handoff[]>("/handoffs?needs_attention=true"),
    refetchInterval: interval,
  });

  useEffect(() => {
    const rows = list.data || [];
    const newcomers = rows.filter((h) => !seen.current.has(h.id));
    if (newcomers.length) {
      setFlash(`${newcomers.length} new handoff(s) need attention`);
      if (soundEnabled) {
        try {
          const ctx = new AudioContext();
          const o = ctx.createOscillator();
          const g = ctx.createGain();
          o.connect(g);
          g.connect(ctx.destination);
          o.frequency.value = 880;
          g.gain.value = 0.05;
          o.start();
          o.stop(ctx.currentTime + 0.15);
        } catch {
          /* ignore */
        }
      }
      newcomers.forEach((h) => seen.current.add(h.id));
      localStorage.setItem(SEEN_KEY, JSON.stringify([...seen.current]));
    }
  }, [list.data, soundEnabled]);

  const review = useMutation({
    mutationFn: (id: number) => apiFetch(`/handoffs/${id}/reviewed`, { method: "PATCH" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["handoffs"] }),
  });

  return (
    <>
      <Header
        title="Human Handoffs"
        lastUpdated={list.dataUpdatedAt ? new Date(list.dataUpdatedAt) : null}
        action={
          <label className="flex items-center gap-2 text-sm text-slate-600">
            <input type="checkbox" checked={soundEnabled} onChange={(e) => setSoundEnabled(e.target.checked)} />
            Enable notification sound
          </label>
        }
      />
      <main className="space-y-4 p-6">
        {flash ? <div className="rounded-md border border-teal-200 bg-teal-50 px-3 py-2 text-sm text-teal-950">{flash}</div> : null}
        <Card className="border-teal-200 bg-teal-50/40 p-4 text-sm text-teal-950">
          Answer transferred calls in your Zoom Phone app. This page shows the specialist summary, consent, and routing
          status only — there is no browser “Answer call” button. Edit the default transfer number in{" "}
          <Link className="font-medium underline" href="/settings">
            Settings → Transfer routing
          </Link>
          .
        </Card>
        <div className="grid gap-4">
          {(list.data || []).map((h) => (
            <Card key={h.id}>
              <CardHeader
                title={h.customer_name}
                description={formatWhen(h.created_at)}
                action={
                  <div className="flex gap-2">
                    <Button
                      variant="secondary"
                      onClick={() => {
                        void navigator.clipboard.writeText(
                          `${h.customer_name}\n${h.service_requested}\n${h.main_need}\n${h.destination}`,
                        );
                      }}
                    >
                      Copy details
                    </Button>
                    <Button onClick={() => review.mutate(h.id)} disabled={review.isPending}>
                      Mark reviewed
                    </Button>
                  </div>
                }
              />
              <div className="space-y-2 p-4 text-sm">
                <div>
                  Service: <strong>{h.service_requested || "—"}</strong>
                </div>
                <div>Need: {h.main_need || "—"}</div>
                <div>Requirements: {h.requirements || "—"}</div>
                <div>Questions: {h.questions || "—"}</div>
                <div>
                  Transfer agreement:{" "}
                  <Badge tone={h.transfer_permission ? "ok" : "warn"}>
                    {h.transfer_permission ? "Customer agreed" : "Not agreed"}
                  </Badge>
                </div>
                <div>
                  Zoom Phone destination: <code>{h.destination || "Not routed"}</code>
                </div>
                {h.call_attempt_id ? (
                  <Link className="text-teal-800 hover:underline" href={`/calls/${h.call_attempt_id}`}>
                    Open call record #{h.call_attempt_id}
                  </Link>
                ) : null}
              </div>
            </Card>
          ))}
          {!list.isLoading && (list.data || []).length === 0 ? (
            <Card className="p-8 text-center text-sm text-slate-500">No unreviewed handoffs.</Card>
          ) : null}
        </div>
      </main>
    </>
  );
}
