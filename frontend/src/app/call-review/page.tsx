"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Header } from "@/components/layout/header";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Card, CardHeader } from "@/components/ui/card";
import { Field, Input, Select } from "@/components/ui/input";
import { apiFetch } from "@/lib/api/client";
import { formatWhen } from "@/lib/utils";

type Item = {
  id: number;
  customer_name: string;
  service: string;
  outcome: string;
  summary?: string | null;
  review_status: string;
  prompt_version_label: string;
  created_at?: string | null;
  is_demo?: boolean;
  mode: string;
};

export default function CallReviewListPage() {
  const [outcome, setOutcome] = useState("");
  const [service, setService] = useState("");
  const [reviewStatus, setReviewStatus] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");

  const qs = useMemo(() => {
    const params = new URLSearchParams();
    if (outcome) params.set("outcome", outcome);
    if (service) params.set("service", service);
    if (reviewStatus) params.set("review_status", reviewStatus);
    if (dateFrom) params.set("date_from", new Date(dateFrom).toISOString());
    if (dateTo) params.set("date_to", new Date(dateTo).toISOString());
    params.set("page_size", "50");
    return params.toString();
  }, [outcome, service, reviewStatus, dateFrom, dateTo]);

  const list = useQuery({
    queryKey: ["call-review", qs],
    queryFn: () => apiFetch<{ items: Item[]; total: number }>(`/call-review?${qs}`),
  });

  return (
    <>
      <Header title="Call Review" />
      <p className="mb-4 text-sm text-slate-600">
        Review completed calls and suggest prompt/knowledge improvements — not model fine-tuning.
      </p>
      <Card className="mb-4">
        <CardHeader title="Filters" />
        <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-5">
          <Field label="Date from">
            <Input type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} />
          </Field>
          <Field label="Date to">
            <Input type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} />
          </Field>
          <Field label="Outcome">
            <Select value={outcome} onChange={(e) => setOutcome(e.target.value)}>
              <option value="">All</option>
              <option value="interested">interested</option>
              <option value="callback_requested">callback_requested</option>
              <option value="not_interested">not_interested</option>
              <option value="pending">pending</option>
            </Select>
          </Field>
          <Field label="Service">
            <Select value={service} onChange={(e) => setService(e.target.value)}>
              <option value="">All</option>
              <option value="google_ads">google_ads</option>
              <option value="meta_ads">meta_ads</option>
              <option value="website">website</option>
              <option value="graphic_design">graphic_design</option>
            </Select>
          </Field>
          <Field label="Review status">
            <Select value={reviewStatus} onChange={(e) => setReviewStatus(e.target.value)}>
              <option value="">All</option>
              <option value="unreviewed">unreviewed</option>
              <option value="in_review">in_review</option>
              <option value="reviewed">reviewed</option>
            </Select>
          </Field>
        </div>
      </Card>

      {list.isLoading ? <p className="text-sm text-slate-500">Loading calls…</p> : null}
      {list.isError ? <Alert tone="danger">{(list.error as Error).message}</Alert> : null}
      {!list.isLoading && !list.data?.items.length ? (
        <Alert tone="info">No completed calls match these filters.</Alert>
      ) : null}

      <div className="space-y-2">
        {(list.data?.items || []).map((item) => (
          <Link
            key={item.id}
            href={`/call-review/${item.id}`}
            className="block rounded-md border border-slate-200 bg-white px-4 py-3 hover:border-teal-600/40"
          >
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium text-slate-900">{item.customer_name}</span>
              <Badge>{item.service || "service unknown"}</Badge>
              <Badge tone="info">{item.outcome}</Badge>
              <Badge tone="neutral">{item.review_status}</Badge>
              {item.is_demo ? <Badge tone="warn">demo / simulated</Badge> : null}
            </div>
            <p className="mt-1 line-clamp-2 text-sm text-slate-600">{item.summary || "No summary yet."}</p>
            <p className="mt-1 text-xs text-slate-500">
              {formatWhen(item.created_at)} · prompt {item.prompt_version_label || "unknown"}
            </p>
          </Link>
        ))}
      </div>
    </>
  );
}
