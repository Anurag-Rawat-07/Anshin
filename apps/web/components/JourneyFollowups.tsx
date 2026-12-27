"use client";

import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Select } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/lib/api";
import type { JourneyStep, JourneyStepResponse, MedicineTime, WhatsAppThread } from "@/lib/types";

const STEPS: { step: JourneyStep; label: string; when: string }[] = [
  { step: "night_before", label: "Night before", when: "19:00: reminder + prep instructions" },
  { step: "visit_day", label: "Visit day", when: "08:00: QUEUE_VISIT_DAY + token update" },
  {
    step: "medicine_reminders",
    label: "Medicine reminder",
    when: "08/13/20:00: from the doctor's visit notes",
  },
];
const TIMES: MedicineTime[] = ["morning", "afternoon", "night"];

/** A5.1: run the journey's later steps now instead of waiting for the api's clock. */
export function JourneyFollowups() {
  const [patients, setPatients] = useState<WhatsAppThread[]>([]);
  const [pid, setPid] = useState("pat_lakshmi");
  const [time, setTime] = useState<MedicineTime>("morning");
  const [busy, setBusy] = useState<JourneyStep | null>(null);
  const [result, setResult] = useState<JourneyStepResponse | string | null>(null);

  useEffect(() => {
    api
      .waThreads()
      .then((all) => setPatients(all.filter((p) => p.patient_id !== null)))
      .catch(() => {});
  }, []);

  const run = async (step: JourneyStep) => {
    setBusy(step);
    try {
      setResult(await api.journeyStep(pid, step, step === "medicine_reminders" ? time : null));
    } catch (e) {
      setResult(String(e));
    } finally {
      setBusy(null);
    }
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle>Journey follow-ups</CardTitle>
        <CardDescription>
          Anshin sends these on its own clock (IST). Run one now for a patient: each update goes out
          once, and a token update again only when the queue moves. The messages appear in{" "}
          <a className="font-medium text-primary hover:underline" href="/whatsapp">
            WhatsApp
          </a>
          .
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <label className="flex items-center gap-2">
            Patient
            <Select value={pid} onChange={(e) => setPid(e.target.value)}>
              {patients.map((p) => (
                <option key={p.thread_id} value={p.thread_id}>
                  {p.name_masked} ({p.lang})
                </option>
              ))}
            </Select>
          </label>
          <label className="flex items-center gap-2">
            Dose time
            <Select value={time} onChange={(e) => setTime(e.target.value as MedicineTime)}>
              {TIMES.map((t) => (
                <option key={t}>{t}</option>
              ))}
            </Select>
          </label>
        </div>
        <div className="flex flex-wrap gap-3">
          {STEPS.map((s) => (
            <Button
              key={s.step}
              variant="outline"
              disabled={busy !== null}
              onClick={() => run(s.step)}
              title={s.when}
            >
              {busy === s.step ? "Running…" : s.label}
            </Button>
          ))}
        </div>
        {typeof result === "string" && <p className="text-sm text-destructive">{result}</p>}
        {result && typeof result !== "string" && (
          <div className="space-y-2 text-sm">
            {result.error ? (
              <p className="text-destructive">Not now: {result.error}</p>
            ) : (
              <p>
                Journey <Badge variant="outline">{result.state}</Badge>
              </p>
            )}
            {result.messages?.map((m) => (
              <div key={m.outbox_id} className="rounded-lg border border-border p-3">
                <Badge variant={m.queued ? "success" : "outline"}>
                  {m.queued ? "queued" : "already sent"}
                </Badge>
                <p className="mt-1 whitespace-pre-line">{m.body}</p>
              </div>
            ))}
            {result.messages?.length === 0 && (
              <p className="text-muted-foreground">Nothing due at that time.</p>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
