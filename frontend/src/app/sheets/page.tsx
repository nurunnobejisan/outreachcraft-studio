"use client";

import React, { useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";

export default function SheetsPage() {
  const [state, setState] = useState<{ last_synced_at?: string; last_inbound_count?: number; last_outbound_count?: number; last_error?: string }>({});
  const [busy, setBusy] = useState(false);

  const load = async () => {
    try {
      const res = await fetch("/api/sheets/status");
      if (res.ok) setState(await res.json());
    } catch {}
  };

  useEffect(() => {
    load();
  }, []);

  const sync = async () => {
    setBusy(true);
    try {
      await fetch("/api/sheets/sync", { method: "POST" });
      await load();
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Google Sheets Sync</h1>
          <p className="text-sm text-muted-foreground">Two-way synchronization of leads and outreach statuses.</p>
        </div>
        <Button onClick={sync} disabled={busy}>
          <RefreshCw className="h-4 w-4" />
          {busy ? "Syncing..." : "Sync Now"}
        </Button>
      </div>
      <Card>
        <CardHeader>
          <CardTitle>Last Sync Summary</CardTitle>
          <CardDescription>Configure Sheet ID and credentials.json in Settings.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-2 text-sm">
          <p>Last synced: <span className="font-mono text-muted-foreground">{state.last_synced_at || "Never"}</span></p>
          <p>Inbound added: <strong>{state.last_inbound_count ?? 0}</strong> | Outbound updated: <strong>{state.last_outbound_count ?? 0}</strong></p>
          {state.last_error && (
            <div className="mt-2 rounded-md border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-700 dark:text-rose-300">
              {state.last_error}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
