"use client";

import React, { useEffect, useState } from "react";
import { Inbox } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { EmptyState, Skeleton } from "@/components/ui/states";

interface ReplyItem {
  id: number;
  business_name: string;
  cleaned_phone: string;
  reply_sentiment: string;
  reply_snippet: string;
}

export default function InboxPage() {
  const [replies, setReplies] = useState<ReplyItem[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    fetch("/api/inbox")
      .then((r) => r.json())
      .then((d) => setReplies(d.replies || []))
      .finally(() => setLoading(false));
  }, []);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">Inbox &amp; Sentiment</h1>
        <p className="text-sm text-muted-foreground">Classified prospect replies and AI Co-Pilot context.</p>
      </div>
      <Card>
        <CardHeader><CardTitle>Replies</CardTitle></CardHeader>
        <CardContent>
          {loading ? (
            <Skeleton className="h-32 w-full" />
          ) : replies.length === 0 ? (
            <EmptyState
              icon={<Inbox className="h-5 w-5" />}
              title="No replies yet"
              description="Incoming prospect replies classified by sentiment will appear here."
            />
          ) : (
            <div className="space-y-3">
              {replies.map((r) => (
                <div key={r.id} className="flex items-start justify-between gap-3 rounded-lg border p-3">
                  <div>
                    <p className="text-sm font-medium">{r.business_name} <span className="font-mono text-xs text-muted-foreground">+{r.cleaned_phone}</span></p>
                    <p className="mt-1 text-xs text-muted-foreground">{r.reply_snippet}</p>
                  </div>
                  <Badge variant={r.reply_sentiment === "Interested" ? "success" : "default"}>{r.reply_sentiment}</Badge>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
