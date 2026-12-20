"use client";

import React, { useEffect, useState } from "react";
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
  CartesianGrid,
} from "recharts";
import {
  Users,
  Smartphone,
  CheckCircle2,
  CalendarClock,
  RefreshCw,
} from "lucide-react";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton, EmptyState } from "@/components/ui/states";

interface SystemStatus {
  version: string;
  python: string;
  db_connected: boolean;
  db_stats: {
    campaigns: number;
    leads: number;
    queued_leads: number;
    sent_or_drafted: number;
    scheduled_followups: number;
  };
  ollama_online: boolean;
  worker_state: string;
}

export default function DashboardPage() {
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const fetchStatus = async () => {
    setLoading(true);
    setError("");
    try {
      const res = await fetch("/api/system/status");
      if (!res.ok) throw new Error("Backend returned an error");
      setStatus(await res.json());
    } catch {
      setError("Could not reach FastAPI backend at 127.0.0.1:8000.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchStatus();
  }, []);

  const stats = status?.db_stats;
  const chartData = [
    { name: "Total Leads", value: stats?.leads ?? 0 },
    { name: "Queued", value: stats?.queued_leads ?? 0 },
    { name: "Sent / Drafted", value: stats?.sent_or_drafted ?? 0 },
    { name: "Follow-Ups", value: stats?.scheduled_followups ?? 0 },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Dashboard</h1>
          <p className="text-sm text-muted-foreground">
            Live overview of campaigns, leads, and automation health.
          </p>
        </div>
        <Button variant="outline" size="sm" onClick={fetchStatus}>
          <RefreshCw className="h-3.5 w-3.5" />
          Refresh
        </Button>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-sm text-rose-700 dark:text-rose-300">
          {error}
        </div>
      )}

      {/* KPI Row */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {loading
          ? Array.from({ length: 4 }).map((_, i) => (
              <Card key={i}>
                <CardHeader className="pb-2">
                  <Skeleton className="h-4 w-24" />
                </CardHeader>
                <CardContent>
                  <Skeleton className="h-8 w-16" />
                </CardContent>
              </Card>
            ))
          : [
              { label: "Total Leads", value: stats?.leads ?? 0, icon: Users },
              { label: "Queued Mobile", value: stats?.queued_leads ?? 0, icon: Smartphone },
              { label: "Sent / Drafted", value: stats?.sent_or_drafted ?? 0, icon: CheckCircle2 },
              { label: "Scheduled Follow-Ups", value: stats?.scheduled_followups ?? 0, icon: CalendarClock },
            ].map(({ label, value, icon: Icon }) => (
              <Card key={label}>
                <CardHeader className="flex flex-row items-center justify-between pb-2">
                  <CardDescription className="font-medium">{label}</CardDescription>
                  <Icon className="h-4 w-4 text-muted-foreground" />
                </CardHeader>
                <CardContent>
                  <p className="text-2xl font-bold tabular-nums">{value}</p>
                </CardContent>
              </Card>
            ))}
      </div>

      {/* Funnel Chart */}
      <Card>
        <CardHeader className="flex flex-row items-center justify-between">
          <div>
            <CardTitle>Outreach Funnel</CardTitle>
            <CardDescription>Current pipeline distribution from SQLite</CardDescription>
          </div>
          <Badge variant={status?.db_connected ? "success" : "warning"}>
            {status?.db_connected ? "SQLite Connected" : "Offline"}
          </Badge>
        </CardHeader>
        <CardContent>
          {loading ? (
            <Skeleton className="h-64 w-full" />
          ) : (stats?.leads ?? 0) === 0 ? (
            <EmptyState
              icon={<Users className="h-5 w-5" />}
              title="No leads yet"
              description="Upload a CSV or XLSX file in the classic dashboard or sync from Google Sheets."
            />
          ) : (
            <div className="h-64 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={chartData} margin={{ top: 8, right: 16, left: 0, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--border))" />
                  <XAxis dataKey="name" tick={{ fontSize: 12, fill: "hsl(var(--muted-foreground))" }} />
                  <YAxis tick={{ fontSize: 12, fill: "hsl(var(--muted-foreground))" }} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "hsl(var(--card))",
                      borderColor: "hsl(var(--border))",
                      borderRadius: "8px",
                    }}
                  />
                  <Bar dataKey="value" fill="hsl(var(--primary))" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
