"use client";

import React, { useEffect, useState } from "react";
import { Save, DatabaseBackup } from "lucide-react";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";

export default function SettingsPage() {
  const [settings, setSettings] = useState<Record<string, string | number | boolean>>({});
  const [message, setMessage] = useState("");

  useEffect(() => {
    fetch("/api/settings")
      .then((r) => r.json())
      .then(setSettings)
      .catch(() => {});
  }, []);

  const save = async () => {
    const res = await fetch("/api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(settings),
    });
    if (res.ok) {
      setSettings(await res.json());
      setMessage("Settings saved.");
    }
  };

  const backup = async () => {
    const res = await fetch("/api/system/backup", { method: "POST" });
    const d = await res.json();
    setMessage(res.ok ? `Backup created: ${d.backup_file}` : "Backup failed.");
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">Settings</h1>
        <p className="text-sm text-muted-foreground">Manage booking URL, business hours, SMTP fallback, and database backups.</p>
      </div>
      <Card>
        <CardHeader>
          <CardTitle>Booking &amp; Hours</CardTitle>
          <CardDescription>Persisted directly in local SQLite.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-muted-foreground">Booking URL</label>
              <input
                value={String(settings.booking_url ?? "")}
                onChange={(e) => setSettings({ ...settings, booking_url: e.target.value })}
                className="w-full rounded-md border bg-background px-3 py-2 text-sm"
              />
            </div>
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-muted-foreground">Google Sheet ID</label>
              <input
                value={String(settings.google_sheet_id ?? "")}
                onChange={(e) => setSettings({ ...settings, google_sheet_id: e.target.value })}
                className="w-full rounded-md border bg-background px-3 py-2 text-sm"
              />
            </div>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button onClick={save}><Save className="h-4 w-4" />Save Settings</Button>
            <Button variant="outline" onClick={backup}><DatabaseBackup className="h-4 w-4" />Backup SQLite</Button>
          </div>
          {message && <p className="text-xs text-muted-foreground">{message}</p>}
        </CardContent>
      </Card>
    </div>
  );
}
