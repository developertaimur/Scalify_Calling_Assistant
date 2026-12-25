import type { Metadata } from "next";
import { IBM_Plex_Sans, Source_Sans_3 } from "next/font/google";
import "./globals.css";
import { Providers } from "@/components/providers";
import { Sidebar } from "@/components/layout/sidebar";

const display = IBM_Plex_Sans({
  subsets: ["latin"],
  weight: ["500", "600", "700"],
  variable: "--font-display",
});
const body = Source_Sans_3({
  subsets: ["latin"],
  weight: ["400", "500", "600"],
  variable: "--font-body",
});

export const metadata: Metadata = {
  title: "Scalify Calling Ops",
  description: "Scalify Agency outbound calling operations dashboard",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  const demo = process.env.NEXT_PUBLIC_DEMO_UI === "true";
  return (
    <html lang="en">
      <body className={`${display.variable} ${body.variable} min-h-screen antialiased`}>
        <Providers>
          {demo ? (
            <div className="bg-amber-100 px-4 py-2 text-center text-sm text-amber-950">
              Demo / sample data banner enabled — not live production statistics.
            </div>
          ) : null}
          <div className="flex min-h-screen flex-col md:flex-row">
            <Sidebar />
            <div className="flex min-w-0 flex-1 flex-col bg-[var(--background)]">{children}</div>
          </div>
        </Providers>
      </body>
    </html>
  );
}
