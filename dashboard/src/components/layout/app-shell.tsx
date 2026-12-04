"use client";

import { usePathname } from "next/navigation";
import { useState } from "react";
import { Menu, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Sidebar } from "@/components/layout/sidebar";
import { Header } from "@/components/layout/header";

const PUBLIC_ROUTES = ["/login"];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [navigationOpen, setNavigationOpen] = useState(false);
  const isPublicRoute = PUBLIC_ROUTES.includes(pathname);

  if (isPublicRoute) {
    return <>{children}</>;
  }

  return (
    <>
      <div className="hidden shrink-0 md:block"><Sidebar /></div>
      {navigationOpen && <div className="fixed inset-0 z-50 flex md:hidden">
        <button aria-label="Dismiss navigation overlay" className="absolute inset-0 bg-black/60" onClick={() => setNavigationOpen(false)} />
        <div className="relative bg-background" onClick={() => setNavigationOpen(false)}>
          <Button variant="ghost" size="icon" aria-label="Close navigation" className="absolute right-2 top-3 z-10" onClick={() => setNavigationOpen(false)}><X /></Button>
          <Sidebar />
        </div>
      </div>}
      <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
        <div className="border-b p-2 md:hidden"><Button variant="ghost" aria-label="Open navigation" onClick={() => setNavigationOpen(true)}><Menu /> Navigation</Button></div>
        <Header />
        <main className="min-w-0 flex-1 overflow-auto bg-muted/20">
          {children}
        </main>
      </div>
    </>
  );
}
