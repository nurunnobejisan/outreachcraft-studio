"use client";

import React, { useEffect, useState } from "react";
import { Save, DatabaseBackup, PlugZap, Send, RefreshCw } from "lucide-react";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";

type ProviderInfo = { name: string; label: string; configured: boolean };
type ProviderList = { active: string; providers: ProviderInfo[] };
type ProviderStatus = {
  active: string;
  ok: boolean;
  state: string;
  detail: string;
  extra?: Record<string, unknown>;
};
type TestSendResult = {
  ok: boolean;
  provider: string;
  status: string;
  message_id?: string;
  error?: string;
};

export default function SettingsPage() {
  const [settings, setSettings] = useState<Record<string, string | number | boolean>>({});
  const [message, setMessage] = useState("");

  // WhatsApp send provider state
  const [providerList, setProviderList] = useState<ProviderList | null>(null);
  const [selectedProvider, setSelectedProvider] = useState("playwright");
  const [providerMessage, setProviderMessage] = useState("");
  const [providerSaving, setProviderSaving] = useState(false);

  // Connection status state
  const [status, setStatus] = useState<ProviderStatus | null>(null);
  const [statusLoading, setStatusLoading] = useState(false);
  const [statusError, setStatusError] = useState("");

  // Test message state
  const [testPhone, setTestPhone] = useState("");
  const [testMessage, setTestMessage] = useState("OutreachCraft Studio test message");
  const [testResult, setTestResult] = useState<TestSendResult | null>(null);
  const [testSending, setTestSending] = useState(false);
  const [testError, setTestError] = useState("");

  const loadProviders = async () => {
    try {
      const res = await fetch("/api/providers");
      if (!res.ok) return;
      const data: ProviderList = await res.json();
      setProviderList(data);
      setSelectedProvider(data.active);
    } catch {
      // ignore — backend may be offline
    }
  };

  const checkStatus = async () => {
    setStatusLoading(true);
    setStatusError("");
    try {
      const res = await fetch("/api/providers/status");
      if (!res.ok) {
        setStatus(null);
        setStatusError(`Status check failed (HTTP ${res.status}).`);
        return;
      }
      setStatus(await res.json());
    } catch {
      setStatus(null);
      setStatusError("Could not reach the backend.");
    } finally {
      setStatusLoading(false);
    }
  };

  useEffect(() => {
    fetch("/api/settings")
      .then((r) => r.json())
      .then(setSettings)
      .catch(() => {});
    loadProviders().then(checkStatus);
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

  const saveProvider = async () => {
    setProviderSaving(true);
    setProviderMessage("");
    try {
      const res = await fetch("/api/providers/select", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ provider: selectedProvider }),
      });
      const data = await res.json();
      if (!res.ok) {
        setProviderMessage(data.detail || "Could not switch provider.");
        return;
      }
      setProviderList(data);
      setSelectedProvider(data.active);
      setProviderMessage(`Active provider is now "${data.active}" (saved to .env).`);
      await checkStatus();
    } catch {
      setProviderMessage("Could not reach the backend.");
    } finally {
      setProviderSaving(false);
    }
  };

  const sendTestMessage = async () => {
    setTestSending(true);
    setTestResult(null);
    setTestError("");
    try {
      const res = await fetch("/api/providers/test-send", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ phone: testPhone, message: testMessage }),
      });
      const data = await res.json();
      if (!res.ok) {
        setTestError(data.detail || `Test send failed (HTTP ${res.status}).`);
        return;
      }
      setTestResult(data as TestSendResult);
    } catch {
      setTestError("Could not reach the backend.");
    } finally {
      setTestSending(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">Settings</h1>
        <p className="text-sm text-muted-foreground">Manage booking URL, business hours, SMTP fallback, and database backups.</p>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>WhatsApp Send Provider</CardTitle>
          <CardDescription>
            Switch between the Playwright WhatsApp Web worker and WaAPI (waapi.app). Credentials
            (<code>WAAPI_TOKEN</code>, <code>WAAPI_INSTANCE_ID</code>) are read from <code>.env</code> only.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-muted-foreground">Provider</label>
              <select
                value={selectedProvider}
                onChange={(e) => setSelectedProvider(e.target.value)}
                className="w-full rounded-md border bg-background px-3 py-2 text-sm"
              >
                {(providerList?.providers ?? [
                  { name: "playwright", label: "Playwright (WhatsApp Web)", configured: true },
                  { name: "waapi", label: "WaAPI (waapi.app)", configured: false },
                ]).map((p) => (
                  <option key={p.name} value={p.name}>
                    {p.label}
                    {p.name === "waapi" && !p.configured ? " — not configured" : ""}
                  </option>
                ))}
              </select>
            </div>
            <div className="flex items-end gap-2">
              <Button onClick={saveProvider} disabled={providerSaving}>
                <Save className="h-4 w-4" />
                {providerSaving ? "Saving..." : "Save Provider"}
              </Button>
              <Button variant="outline" onClick={checkStatus} disabled={statusLoading}>
                <RefreshCw className="h-4 w-4" />
                {statusLoading ? "Checking..." : "Check Connection"}
              </Button>
            </div>
          </div>

          {providerMessage && <p className="text-xs text-muted-foreground">{providerMessage}</p>}

          <div className="rounded-md border p-3 text-sm">
            <div className="flex items-center gap-2 font-medium">
              <PlugZap className="h-4 w-4" />
              Connection Status
              {status && (
                <span
                  className={`rounded-full px-2 py-0.5 text-xs ${
                    status.ok
                      ? "bg-emerald-100 text-emerald-800"
                      : "bg-amber-100 text-amber-800"
                  }`}
                >
                  {status.ok ? "ready" : status.state || "not ready"}
                </span>
              )}
            </div>
            {status && (
              <p className="mt-1 text-xs text-muted-foreground">
                Provider: <span className="font-medium">{status.active}</span> — {status.detail}
              </p>
            )}
            {statusError && <p className="mt-1 text-xs text-red-600">{statusError}</p>}
            {!status && !statusError && !statusLoading && (
              <p className="mt-1 text-xs text-muted-foreground">Click &quot;Check Connection&quot; to query the active provider.</p>
            )}
          </div>

          <div className="space-y-2 rounded-md border p-3">
            <div className="flex items-center gap-2 text-sm font-medium">
              <Send className="h-4 w-4" />
              Send Test Message
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="space-y-1.5">
                <label className="text-xs font-medium text-muted-foreground">Phone (E.164, e.g. +39 333 123 4567)</label>
                <input
                  value={testPhone}
                  onChange={(e) => setTestPhone(e.target.value)}
                  placeholder="+39 333 123 4567"
                  className="w-full rounded-md border bg-background px-3 py-2 text-sm"
                />
              </div>
              <div className="space-y-1.5">
                <label className="text-xs font-medium text-muted-foreground">Message</label>
                <input
                  value={testMessage}
                  onChange={(e) => setTestMessage(e.target.value)}
                  className="w-full rounded-md border bg-background px-3 py-2 text-sm"
                />
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Button
                variant="outline"
                onClick={sendTestMessage}
                disabled={testSending || testPhone.trim().length < 7 || testMessage.trim().length === 0}
              >
                <Send className="h-4 w-4" />
                {testSending ? "Sending..." : "Send Test Message"}
              </Button>
              {testResult && (
                <span className={`text-xs ${testResult.ok ? "text-emerald-700" : "text-red-600"}`}>
                  {testResult.ok
                    ? `Sent via ${testResult.provider}${testResult.message_id ? ` (id: ${testResult.message_id})` : ""}.`
                    : `Failed via ${testResult.provider}: ${testResult.error || testResult.status}`}
                </span>
              )}
              {testError && <span className="text-xs text-red-600">{testError}</span>}
            </div>
            <p className="text-xs text-muted-foreground">
              Every test send is recorded in the send audit log. Suppressed (unsubscribed) numbers are blocked.
            </p>
          </div>
        </CardContent>
      </Card>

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
