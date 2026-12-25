type Tone = "neutral" | "ok" | "warn" | "danger" | "info";

export function smsStatusTone(status?: string | null): Tone {
  switch ((status || "").toLowerCase()) {
    case "delivered":
    case "provider_accepted":
    case "simulated":
      return "ok";
    case "scheduled":
    case "pending":
    case "queued":
    case "sending":
      return "info";
    case "failed":
      return "danger";
    case "cancelled":
      return "neutral";
    default:
      return "neutral";
  }
}

export function callModeTone(mode?: string | null): Tone {
  return mode === "live" ? "warn" : "info";
}

export function campaignStatusTone(status?: string | null): Tone {
  switch (status) {
    case "running":
      return "ok";
    case "paused":
      return "warn";
    case "stopped":
    case "completed":
      return "neutral";
    default:
      return "info";
  }
}

export const SERVICE_OPTIONS = [
  { value: "website_development", label: "Website development" },
  { value: "google_ads", label: "Google Ads" },
  { value: "meta_ads", label: "Meta Ads" },
  { value: "graphic_design", label: "Graphic design" },
  { value: "other", label: "Other / not specified" },
] as const;

export function serviceLabel(code?: string | null) {
  if (!code) return "—";
  return SERVICE_OPTIONS.find((s) => s.value === code)?.label || code.replaceAll("_", " ");
}

/** Light client-side E.164 check; server still validates. */
export function looksLikeE164(value: string) {
  return /^\+[1-9]\d{7,14}$/.test(value.trim());
}

export function previewTemplate(template: string, samples: Record<string, string>) {
  let text = template || "";
  for (const [key, value] of Object.entries(samples)) {
    text = text.split(`{{${key}}}`).join(value);
  }
  return text;
}
