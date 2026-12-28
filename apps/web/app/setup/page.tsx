"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  Check,
  Download,
  FileSpreadsheet,
  Loader2,
  Phone,
  RotateCcw,
  Upload,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, Section } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { API_URL, api } from "@/lib/api";
import type { ClinicDoctor, ClinicHours, ClinicNow, ClinicPreview } from "@/lib/types";
import { cn, errorText } from "@/lib/utils";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const LANGS: Record<string, string> = {
  kn: "Kannada",
  hi: "Hindi",
  en: "English",
  ta: "Tamil",
  te: "Telugu",
  ml: "Malayalam",
  mr: "Marathi",
  ur: "Urdu",
  bn: "Bengali",
  gu: "Gujarati",
};

/** "17:30" -> "5:30 pm": the way the sheet and the staff say it. */
function clock12(t: string): string {
  const [h, m] = t.split(":").map(Number);
  return `${h % 12 || 12}:${String(m).padStart(2, "0")} ${h < 12 ? "am" : "pm"}`;
}

function plural(n: number, one: string): string {
  return `${n} ${one}${n === 1 ? "" : "s"}`;
}

/** The week at a glance, so a wrong day is easy to see before anybody confirms it. */
function Week({ hours }: { hours: ClinicHours }) {
  const names = hours.days.map((d) => DAYS[d]).join(", ");
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
      <span className="flex gap-0.5" role="img" aria-label={names}>
        {DAYS.map((d, i) => (
          <span
            key={d}
            aria-hidden
            className={cn(
              "grid h-6 w-6 place-items-center rounded text-[11px] font-medium",
              hours.days.includes(i)
                ? "bg-primary text-primary-foreground"
                : "bg-muted text-muted-foreground/60",
            )}
          >
            {d[0]}
          </span>
        ))}
      </span>
      <span className="w-full text-sm tabular-nums sm:w-auto">
        {clock12(hours.start)} – {clock12(hours.end)}
      </span>
    </div>
  );
}

function DoctorRow({ d }: { d: ClinicDoctor }) {
  const languages = d.languages.map((l) => LANGS[l] ?? l).join(", ");
  return (
    <li className="grid gap-x-6 gap-y-2 px-5 py-4 md:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)_auto]">
      <div className="min-w-0">
        <p className="font-medium">{d.name}</p>
        <p className="mt-0.5 text-[13px] text-muted-foreground">
          {[d.qualification, languages].filter(Boolean).join(" · ") || "No languages given"}
        </p>
        <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
          <Badge>{d.department}</Badge>
          {!d.by_reason && <Badge variant="warning">Only when the caller asks for it</Badge>}
        </div>
      </div>
      <div className="space-y-1.5">
        {d.hours.map((h, i) => (
          <Week key={i} hours={h} />
        ))}
      </div>
      <p className="text-[13px] text-muted-foreground md:text-right">
        <span className="block text-base font-semibold tabular-nums text-foreground">
          {d.slots_per_week}
        </span>
        visits a week, {d.minutes} min each
      </p>
    </li>
  );
}

function Problems({ items }: { items: ClinicPreview["problems"] }) {
  if (!items.length) return null;
  return (
    <div
      role="alert"
      className="rounded-xl border border-warning/30 bg-warning-soft px-4 py-3 text-sm text-warning-foreground"
    >
      <p className="flex items-center gap-2 font-medium">
        <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden />
        {plural(items.length, "row")} not used. Correct the sheet and upload it again, or go on
        without {items.length === 1 ? "it" : "them"}.
      </p>
      <ul className="mt-1.5 space-y-0.5 pl-6">
        {items.map((p, i) => (
          <li key={i}>
            {p.row > 0 && <span className="font-medium">Row {p.row}: </span>}
            {p.text}
          </li>
        ))}
      </ul>
    </div>
  );
}

export default function ClinicSetupPage() {
  const [now, setNow] = useState<ClinicNow | null>(null);
  const [preview, setPreview] = useState<ClinicPreview | null>(null);
  const [fileName, setFileName] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState<"read" | "use" | "reset" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [over, setOver] = useState(false);
  const picker = useRef<HTMLInputElement>(null);

  useEffect(() => {
    api
      .clinic()
      .then(setNow)
      .catch(() => setError("Can't reach the API. Is the api container running?"));
  }, []);

  const run = async (what: "read" | "use" | "reset", work: () => Promise<void>) => {
    setBusy(what);
    setError(null);
    try {
      await work();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(null);
    }
  };

  const read = (file: File | undefined) => {
    if (!file) return;
    setPreview(null);
    setDone(false);
    setFileName(file.name);
    void run("read", async () => {
      const p = await api.clinicPreview(file);
      setPreview(p);
      setName(p.clinic_name ?? "");
    });
  };

  const use = () =>
    run("use", async () => {
      setNow(await api.useClinic(name.trim(), preview!.doctors));
      setPreview(null);
      setDone(true);
    });

  const reset = () =>
    run("reset", async () => {
      setNow(await api.resetClinic());
      setPreview(null);
      setDone(false);
    });

  const doctors = preview?.doctors ?? [];

  return (
    <div className="space-y-7">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Clinic setup</h1>
        <p className="text-sm text-muted-foreground">
          Upload a clinic&apos;s own list of doctors. Anshin then books visits with them.
        </p>
      </div>

      {error && (
        <p
          role="alert"
          className="rounded-xl border border-destructive/25 bg-destructive-soft px-4 py-3 text-sm text-destructive"
        >
          {error}
        </p>
      )}

      <Section title="Anshin works for">
        <Card className={cn(done && "animate-arrive")}>
          <CardContent className="flex flex-wrap items-center gap-x-6 gap-y-3 pt-4">
            <div className="min-w-0 flex-1">
              <p className="flex items-center gap-2 text-lg font-semibold">
                {now?.name ?? "…"}
                {done && <Check className="h-5 w-5 text-success" aria-label="Saved" />}
              </p>
              <p className="text-sm text-muted-foreground">
                {now?.doctors.map((d) => `${d.name} (${d.department})`).join(" · ")}
              </p>
            </div>
            {now?.uploaded && (
              <div className="flex flex-wrap gap-2">
                <Button variant="outline" onClick={reset} disabled={busy !== null}>
                  {busy === "reset" ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <RotateCcw className="h-4 w-4" />
                  )}
                  Back to the demo hospital
                </Button>
                <Button asChild>
                  <Link href="/call">
                    <Phone className="h-4 w-4" /> Call Anshin
                  </Link>
                </Button>
              </div>
            )}
          </CardContent>
        </Card>
        {now?.uploaded && (
          <p className="text-xs text-muted-foreground">
            Visits that are already booked keep their doctor. Anshin does not use the demo
            hospital&apos;s timings, visiting rules or prices for this clinic. For a price, it asks
            the front desk to call the patient back.
          </p>
        )}
      </Section>

      <Section
        title="Upload a list"
        action={
          <a
            href={`${API_URL}/api/clinic/example.xlsx`}
            className="inline-flex items-center gap-1.5 text-[13px] font-medium text-primary hover:underline"
          >
            <Download className="h-3.5 w-3.5" /> Example sheet
          </a>
        }
      >
        <button
          type="button"
          onClick={() => picker.current?.click()}
          onDragOver={(e) => {
            e.preventDefault();
            setOver(true);
          }}
          onDragLeave={() => setOver(false)}
          onDrop={(e) => {
            e.preventDefault();
            setOver(false);
            if (busy === null) read(e.dataTransfer.files[0]);
          }}
          disabled={busy !== null}
          className={cn(
            "flex w-full flex-col items-center gap-1 rounded-xl border border-dashed px-5 py-8 text-center transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40",
            over ? "border-primary bg-accent" : "border-border bg-card/60 hover:bg-card",
          )}
        >
          {busy === "read" ? (
            <Loader2 className="h-6 w-6 animate-spin text-primary" />
          ) : (
            <Upload className="h-6 w-6 text-primary" />
          )}
          <span className="text-sm font-medium">
            {busy === "read"
              ? `Reading ${fileName}`
              : "Choose an Excel or CSV file, or drop it here"}
          </span>
          <span className="text-[13px] text-muted-foreground">
            Columns: Doctor, Department, Days, From, To. Nothing is saved until you confirm.
          </span>
        </button>
        <input
          ref={picker}
          type="file"
          accept=".xlsx,.csv"
          className="hidden"
          aria-label="List of doctors"
          onChange={(e) => {
            read(e.target.files?.[0]);
            e.target.value = ""; // the same file again, after a correction
          }}
        />
      </Section>

      {preview && (
        <Section title="Check it" count={doctors.length || undefined}>
          <Problems items={preview.problems} />
          {doctors.length > 0 && (
            <Card>
              <div className="flex flex-wrap items-end gap-3 border-b border-border px-5 py-4">
                <label className="min-w-0 flex-1 text-[13px] font-medium">
                  Name of the clinic
                  <Input
                    value={name}
                    maxLength={80}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="As patients know it"
                    className="mt-1 block w-full max-w-md text-sm font-normal"
                  />
                </label>
                <span className="flex items-center gap-1.5 text-[13px] text-muted-foreground">
                  <FileSpreadsheet className="h-4 w-4" /> {fileName}
                </span>
              </div>
              <ul className="divide-y divide-border">
                {doctors.map((d) => (
                  <DoctorRow key={d.name} d={d} />
                ))}
              </ul>
              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border px-5 py-4">
                <p className="text-[13px] text-muted-foreground">
                  Anshin will offer only these doctors, for the next 14 days.
                </p>
                <Button onClick={use} disabled={busy !== null || name.trim().length < 2}>
                  {busy === "use" ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <ArrowRight className="h-4 w-4" />
                  )}
                  Use {plural(doctors.length, "doctor")}
                </Button>
              </div>
            </Card>
          )}
        </Section>
      )}
    </div>
  );
}
