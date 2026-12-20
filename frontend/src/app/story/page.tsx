"use client";

import React, { useState } from "react";
import { ImagePlus, Upload } from "lucide-react";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";

export default function StoryPage() {
  const [headline, setHeadline] = useState("Boost Your Google Maps Ranking");
  const [subtitle, setSubtitle] = useState("More local calls, bookings & reviews in 30 days.");
  const [cta, setCta] = useState("DM INFO Now");
  const [lang, setLang] = useState("en");
  const [theme, setTheme] = useState("indigo_emerald");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ filename: string; image_url: string; caption: string } | null>(null);
  const [status, setStatus] = useState("");

  const generate = async () => {
    setBusy(true);
    setStatus("");
    try {
      const res = await fetch("/api/story/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ headline, subtitle, cta, lang, theme, use_ollama: true }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Generation failed");
      setResult(data);
      setStatus("Story image and caption generated.");
    } catch (err) {
      setStatus(err instanceof Error ? err.message : "Failed to generate story.");
    } finally {
      setBusy(false);
    }
  };

  const upload = async () => {
    if (!result) return;
    setBusy(true);
    try {
      const res = await fetch("/api/story/upload", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ filename: result.filename, caption: result.caption, headless: false }),
      });
      const data = await res.json();
      setStatus(data.status === "uploaded" ? "Uploaded to WhatsApp Status." : data.detail || "Upload failed.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">Story Studio</h1>
        <p className="text-sm text-muted-foreground">Generate 1080x1920 WhatsApp Status cards and upload directly.</p>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <Card className="lg:col-span-7">
          <CardHeader>
            <CardTitle>Story Content</CardTitle>
            <CardDescription>Customize headline, language, and visual theme.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-muted-foreground">Headline</label>
              <input value={headline} onChange={(e) => setHeadline(e.target.value)} className="w-full rounded-md border bg-background px-3 py-2 text-sm" />
            </div>
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-muted-foreground">Subtitle</label>
              <textarea value={subtitle} onChange={(e) => setSubtitle(e.target.value)} rows={2} className="w-full rounded-md border bg-background px-3 py-2 text-sm" />
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div className="space-y-1.5">
                <label className="text-xs font-medium text-muted-foreground">CTA</label>
                <input value={cta} onChange={(e) => setCta(e.target.value)} className="w-full rounded-md border bg-background px-3 py-2 text-sm" />
              </div>
              <div className="space-y-1.5">
                <label className="text-xs font-medium text-muted-foreground">Language</label>
                <select value={lang} onChange={(e) => setLang(e.target.value)} className="w-full rounded-md border bg-background px-3 py-2 text-sm">
                  <option value="en">English</option>
                  <option value="it">Italian</option>
                  <option value="bn">Bangla</option>
                </select>
              </div>
              <div className="space-y-1.5">
                <label className="text-xs font-medium text-muted-foreground">Theme</label>
                <select value={theme} onChange={(e) => setTheme(e.target.value)} className="w-full rounded-md border bg-background px-3 py-2 text-sm">
                  <option value="indigo_emerald">Indigo Emerald</option>
                  <option value="midnight_slate">Midnight Slate</option>
                  <option value="emerald_fresh">Emerald Fresh</option>
                </select>
              </div>
            </div>
            <div className="flex flex-wrap gap-2 pt-2">
              <Button onClick={generate} disabled={busy}>
                <ImagePlus className="h-4 w-4" />
                {busy ? "Working..." : "Generate Story"}
              </Button>
              <Button variant="accent" onClick={upload} disabled={!result || busy}>
                <Upload className="h-4 w-4" />
                Upload to WhatsApp
              </Button>
            </div>
            {status && <p className="text-xs text-muted-foreground">{status}</p>}
          </CardContent>
        </Card>

        <Card className="lg:col-span-5 flex items-center justify-center p-6">
          {result ? (
            <img src={`${result.image_url}?t=${Date.now()}`} alt="Generated WhatsApp Story" className="w-60 rounded-xl border shadow-md" />
          ) : (
            <div className="flex aspect-[9/16] w-60 items-center justify-center rounded-xl border border-dashed text-center text-xs text-muted-foreground p-4">
              9:16 Preview appears here after generating a story.
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}
