import type { Metadata, Viewport } from "next";
import "./globals.css";
import { Providers } from "@/components/providers";
import { Sidebar } from "@/components/shell/Sidebar";
import { SWRegister } from "@/components/shell/SWRegister";

export const metadata: Metadata = {
  title: "BarkWatcher",
  description: "AI-powered puppy monitoring",
  manifest: "/manifest.json",
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  themeColor: "#0b0e1a",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="dark" suppressHydrationWarning>
      <head />
      <body className="min-h-screen antialiased" suppressHydrationWarning>
        <SWRegister />
        <Providers>
          <div className="flex min-h-screen">
            <Sidebar />
            <main className="flex-1 p-4 md:p-8">{children}</main>
          </div>
        </Providers>
      </body>
    </html>
  );
}
