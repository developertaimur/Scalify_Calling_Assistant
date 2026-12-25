"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState, useTransition } from "react";
import {
  LayoutDashboard,
  Users,
  Megaphone,
  Phone,
  Handshake,
  CalendarClock,
  MessageSquare,
  Settings,
  BookOpen,
  ClipboardCheck,
  Menu,
  X,
} from "lucide-react";
import { cn } from "@/lib/utils";

const NAV = [
  { href: "/", label: "Overview", icon: LayoutDashboard },
  { href: "/leads", label: "Leads", icon: Users },
  { href: "/campaigns", label: "Campaigns", icon: Megaphone },
  { href: "/calls", label: "Calls", icon: Phone },
  { href: "/call-review", label: "Call Review", icon: ClipboardCheck },
  { href: "/knowledge", label: "Knowledge & Pitch", icon: BookOpen },
  { href: "/handoffs", label: "Human Handoffs", icon: Handshake },
  { href: "/callbacks", label: "Callbacks", icon: CalendarClock },
  { href: "/sms", label: "SMS", icon: MessageSquare },
  { href: "/settings", label: "Settings", icon: Settings },
] as const;

function isActive(pathname: string, href: string) {
  return href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
}

function NavButtons({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = usePathname();
  const router = useRouter();
  const [pendingHref, setPendingHref] = useState<string | null>(null);
  const [isPending, startTransition] = useTransition();

  useEffect(() => {
    setPendingHref(null);
  }, [pathname]);

  useEffect(() => {
    for (const item of NAV) {
      router.prefetch(item.href);
    }
  }, [router]);

  const shownPath = pendingHref ?? pathname;

  return (
    <nav className="relative z-10 flex-1 space-y-1 overflow-y-auto p-3" aria-label="Main">
      {NAV.map((item) => {
        const active = isActive(shownPath, item.href);
        const Icon = item.icon;
        return (
          <Link
            key={item.href}
            href={item.href}
            prefetch
            className={cn(
              "flex w-full cursor-pointer items-center gap-2 rounded-md px-3 py-2.5 text-left text-sm no-underline transition-colors",
              active ? "bg-teal-600/30 text-white" : "text-slate-300 hover:bg-white/10 hover:text-white",
              isPending && pendingHref === item.href ? "opacity-80" : null,
            )}
            aria-current={active ? "page" : undefined}
            onMouseEnter={() => router.prefetch(item.href)}
            onClick={(e) => {
              // Close drawer immediately — don't wait for the route to finish.
              onNavigate?.();
              if (pathname === item.href) {
                e.preventDefault();
                return;
              }
              e.preventDefault();
              setPendingHref(item.href);
              startTransition(() => {
                router.push(item.href);
              });
            }}
          >
            <Icon className="h-4 w-4 shrink-0" aria-hidden />
            {item.label}
          </Link>
        );
      })}
    </nav>
  );
}

export function Sidebar() {
  const pathname = usePathname();
  const router = useRouter();
  const [open, setOpen] = useState(false);

  useEffect(() => {
    setOpen(false);
  }, [pathname]);

  // Warm route bundles as soon as the shell mounts (dev compile + prod prefetch).
  useEffect(() => {
    for (const item of NAV) {
      router.prefetch(item.href);
    }
  }, [router]);

  useEffect(() => {
    const mq = window.matchMedia("(min-width: 768px)");
    const sync = () => {
      if (mq.matches) setOpen(false);
    };
    sync();
    mq.addEventListener("change", sync);
    return () => mq.removeEventListener("change", sync);
  }, []);

  useEffect(() => {
    if (!open) return;
    for (const item of NAV) {
      router.prefetch(item.href);
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", onKey);
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      window.removeEventListener("keydown", onKey);
      document.body.style.overflow = prev;
    };
  }, [open, router]);

  if (pathname.startsWith("/login")) return null;

  return (
    <>
      {/* Mobile top bar */}
      <div className="sticky top-0 z-30 flex items-center justify-between border-b border-slate-200 bg-white px-4 py-3 md:hidden">
        <div>
          <div className="text-[10px] uppercase tracking-wider text-teal-800">Scalify Agency</div>
          <div className="text-sm font-semibold text-slate-900">Calling Ops</div>
        </div>
        <button
          type="button"
          className="cursor-pointer rounded-md border border-slate-200 p-2 text-slate-700"
          aria-label={open ? "Close menu" : "Open menu"}
          aria-expanded={open}
          onClick={() => setOpen((v) => !v)}
        >
          {open ? <X className="h-4 w-4" /> : <Menu className="h-4 w-4" />}
        </button>
      </div>

      {/* Desktop sidebar */}
      <aside className="relative z-20 hidden min-h-screen w-60 shrink-0 flex-col bg-[#0b1f3a] text-slate-100 md:flex">
        <div className="border-b border-white/10 px-4 py-5">
          <div className="text-xs uppercase tracking-wider text-teal-200/80">Scalify Agency</div>
          <div className="mt-1 text-lg font-semibold">Calling Ops</div>
        </div>
        <NavButtons />
        <p className="mt-auto border-t border-white/10 p-3 text-[11px] leading-relaxed text-slate-400">
          Voice path stays on the Python backend. This UI does not answer Zoom Phone transfers.
        </p>
      </aside>

      {/* Mobile drawer — panel left, dimmer right (never covers links) */}
      {open ? (
        <div
          className="fixed inset-0 z-50 flex md:hidden"
          role="dialog"
          aria-modal="true"
          aria-label="Navigation"
        >
          <aside className="relative z-10 flex h-full w-64 max-w-[85vw] shrink-0 flex-col overflow-y-auto bg-[#0b1f3a] text-slate-100 shadow-2xl">
            <div className="flex items-center justify-between border-b border-white/10 px-4 py-3">
              <div>
                <div className="text-xs uppercase tracking-wider text-teal-200/80">Scalify Agency</div>
                <div className="text-sm font-semibold">Menu</div>
              </div>
              <button
                type="button"
                className="cursor-pointer rounded-md border border-white/20 p-2 text-slate-100"
                aria-label="Close menu"
                onClick={() => setOpen(false)}
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <NavButtons onNavigate={() => setOpen(false)} />
            <p className="mt-auto border-t border-white/10 p-3 text-[11px] leading-relaxed text-slate-400">
              Voice path stays on the Python backend. This UI does not answer Zoom Phone transfers.
            </p>
          </aside>
          <button
            type="button"
            className="h-full min-w-0 flex-1 cursor-pointer bg-slate-900/50"
            aria-label="Close navigation overlay"
            onClick={() => setOpen(false)}
          />
        </div>
      ) : null}
    </>
  );
}
