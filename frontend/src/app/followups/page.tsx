"use client";

import React, { useEffect, useState } from "react";
import { CalendarClock } from "lucide-react";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { EmptyState, Skeleton } from "@/components/ui/states";

interface SequenceRow {
  id: number;
  lead_id: number;
  business_name: string;
  step: number;
  scheduled_for: string;
  status: string;
  message_text: string;
}

export default function FollowUpsPage() {
  const [rows, setRows] = useState<SequenceRow[]>([]);
  const [loading, setLoading] = useState(true);

  const load = async () => {
    setLoading(true);
    try {
      const res = await fetch("/api/followups");
      if (res.ok) setRows((await res.json()).sequences || []);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const cancel = async (leadId: number) => {
    await fetch(`/api/followups/${leadId}/cancel`, { method: "POST" });
    load();
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Follow-Up Sequences</h1>
          <p className="text-sm text-muted-foreground">APScheduler Day 3, 7, and 14 outreach steps.</p>
        </div>
        <Button variant="outline" size="sm" onClick={load}>Refresh</Button>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Scheduled Steps</CardTitle>
          <CardDescription>Auto-cancelled when a lead replies or books a call.</CardDescription>
        </CardHeader>
        <CardContent>
          {loading ? (
            <Skeleton className="h-40 w-full" />
          ) : rows.length === 0 ? (
            <EmptyState
              icon={<CalendarClock className="h-5 w-5" />}
              title="No scheduled follow-ups"
              description="Start a campaign to enroll leads into Day 3, Day 7, and Day 14 sequences."
            />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b text-muted-foreground">
                  <tr>
                    <th className="py-2 pr-4">Business</th>
                    <th className="py-2 pr-4">Step</th>
                    <th className="py-2 pr-4">Scheduled (UTC)</th>
                    <th className="py-2 pr-4">Status</th>
                    <th className="py-2 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {rows.map((r) => (
                    <tr key={r.id}>
                      <td className="py-2.5 pr-4 font-medium">{r.business_name}</td>
                      <td className="py-2.5 pr-4">Step {r.step}</td>
                      <td className="py-2.5 pr-4 font-mono text-muted-foreground">{r.scheduled_for}</td>
                      <td className="py-2.5 pr-4"><Badge variant={r.status === "Scheduled" ? "default" : "outline"}>{r.status}</Badge></td>
                      <td className="py-2.5 text-right">
                        {r.status === "Scheduled" && (
                          <Button variant="ghost" size="sm" onClick={() => cancel(r.lead_id)}>Cancel</Button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
