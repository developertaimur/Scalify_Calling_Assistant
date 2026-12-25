"use client";

import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useLiveCallMonitor } from "@/components/live-call-monitor";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { apiFetch } from "@/lib/api/client";
import { formatWhen } from "@/lib/utils";

type Readiness = {
  dry_run: boolean;
  mode: string;
  issues: string[];
};

type Worker = { status: string; last_seen_at?: string | null; detail?: string };

export function Header({
  title,
  action,
  lastUpdated,
  stale,
}: {
  title: string;
  action?: React.ReactNode;
  lastUpdated?: Date | null;
  stale?: boolean;
}) {
  const qc = useQueryClient();
  const [connecting, setConnecting] = useState(false);
  const [connectMsg, setConnectMsg] = useState("");

  const readiness = useQuery({
    queryKey: ["readiness"],
    queryFn: () => apiFetch<Readiness>("/readiness"),
    refetchInterval: 15000,
    staleTime: 5000,
    retry: 1,
  });
  const worker = useQuery({
    queryKey: ["worker"],
    queryFn: () => apiFetch<Worker>("/ops/worker"),
    refetchInterval: 15000,
    staleTime: 5000,
    retry: 1,
  });
  const live = useLiveCallMonitor();
  const backendOk = readiness.isSuccess && !!readiness.data && !readiness.isError;
  const mode = readiness.data?.mode || (readiness.isPending ? "loading" : "unknown");
  const workerStatus = worker.data?.status || (worker.isPending ? "loading" : "unknown");
  const livePhase = live.data?.active ? live.data.phase : null;

  async function connectBackend() {
    setConnecting(true);
    setConnectMsg("");
    try {
      await Promise.all([
        readiness.refetch({ throwOnError: true }),
        worker.refetch(),
      ]);
      await qc.invalidateQueries();
      setConnectMsg("Backend connected.");
    } catch (e) {
      setConnectMsg(
        e instanceof Error
          ? `Could not connect: ${e.message}. Start the API with python -m scalify_calling on port 8000.`
          : "Backend unreachable. Start the API on http://127.0.0.1:8000.",
      );
    } finally {
      setConnecting(false);
    }
  }

  return (
    <header className="border-b border-slate-200 bg-white px-4 py-4 sm:px-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0 flex-1">
          <h1 className="text-xl font-semibold text-slate-900">{title}</h1>
          <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
            <Badge tone={mode === "simulation" ? "info" : "warn"}>
              Mode: {mode === "simulation" ? "Simulation" : mode === "live_test" ? "Live test" : "Unknown"}
            </Badge>
            <Badge tone={backendOk ? "ok" : "danger"}>
              Backend: {backendOk ? "Connected" : readiness.isPending ? "Checking…" : "Unreachable"}
            </Badge>
            <Badge
              tone={
                workerStatus === "ok" ? "ok" : workerStatus === "stale" ? "warn" : "neutral"
              }
            >
              Worker: {workerStatus === "ok" ? "OK" : workerStatus === "stale" ? "Stale" : "Unknown"}
            </Badge>
            {livePhase === "connected" ? (
              <Badge tone="ok">
                Call connected
                {live.data?.signal?.label ? ` · ${live.data.signal.label}` : ""}
              </Badge>
            ) : livePhase === "dialing" ? (
              <Badge tone="warn">Live calling: dialing</Badge>
            ) : livePhase ? (
              <Badge tone="info">Live calling: active</Badge>
            ) : null}
            {stale ? <Badge tone="warn">Data may be stale</Badge> : null}
            {lastUpdated ? (
              <span className="text-slate-500">Updated {formatWhen(lastUpdated.toISOString())}</span>
            ) : null}
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <Button
              variant={backendOk ? "secondary" : "primary"}
              disabled={connecting}
              onClick={() => void connectBackend()}
              aria-label={backendOk ? "Refresh backend connection" : "Connect to backend"}
            >
              {connecting
                ? "Connecting…"
                : readiness.isFetching && !readiness.isFetched
                  ? "Checking…"
                  : backendOk
                    ? "Refresh connection"
                    : "Connect backend"}
            </Button>
            {!backendOk ? (
              <span className="text-xs text-rose-700">
                API expected at <code>http://127.0.0.1:8000</code>
              </span>
            ) : null}
          </div>
          {connectMsg ? (
            <p className={`mt-2 text-xs ${backendOk ? "text-emerald-800" : "text-rose-700"}`}>{connectMsg}</p>
          ) : null}
          <p className="mt-2 max-w-3xl text-xs text-slate-500">
            Live mode is controlled by backend <code>DRY_RUN</code> in <code>.env</code> (restart required). The
            browser cannot flip live calling on its own.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {action}
          <Button
            variant="secondary"
            onClick={() => {
              fetch("/api/auth/logout", { method: "POST" }).finally(() => {
                window.location.href = "/login";
              });
            }}
          >
            Sign out
          </Button>
        </div>
      </div>
    </header>
  );
}
