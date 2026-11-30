"use client";

import { useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { fieldClass } from "@/components/ui/input";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import type { Medicine, MedicineTime, VisitNotesResponse } from "@/lib/types";

const TIMES: MedicineTime[] = ["morning", "afternoon", "night"];
const blank = (): Medicine => ({ name: "", instructions: "", times: ["morning"], days: 30 });

/** A5.1: the doctor's notes after the visit. Saving moves the journey to FOLLOW_UP; each
 *  medicine becomes a WhatsApp reminder in the patient's language, copied as typed. */
export function VisitNotesForm({
  journeyId,
  onSaved,
}: {
  journeyId: string;
  onSaved?: (r: VisitNotesResponse) => void;
}) {
  const [doctor, setDoctor] = useState("");
  const [note, setNote] = useState("");
  const [meds, setMeds] = useState<Medicine[]>([blank()]);
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [saved, setSaved] = useState<VisitNotesResponse | null>(null);

  const edit = (i: number, patch: Partial<Medicine>) =>
    setMeds((ms) => ms.map((m, j) => (j === i ? { ...m, ...patch } : m)));
  const toggle = (i: number, t: MedicineTime) => {
    const times = meds[i].times.includes(t)
      ? meds[i].times.filter((x) => x !== t)
      : TIMES.filter((x) => x === t || meds[i].times.includes(x));
    edit(i, { times });
  };
  const valid =
    doctor.trim() !== "" &&
    meds.every((m) => m.name.trim() !== "" && m.times.length > 0 && m.days >= 1 && m.days <= 90);

  const save = async () => {
    setSaving(true);
    setErr(null);
    try {
      const r = await api.saveVisitNotes(journeyId, {
        doctor: doctor.trim(),
        note: note.trim(),
        staff: doctor.trim(),
        medicines: meds.map((m) => ({
          ...m,
          name: m.name.trim(),
          instructions: m.instructions.trim(),
        })),
      });
      setSaved(r);
      onSaved?.(r);
    } catch (e) {
      setErr(String(e));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle>Visit notes</CardTitle>
        <CardDescription>
          For the doctor after the visit. Medicines are sent to the patient as WhatsApp reminders at
          each time, in their language, exactly as written here. Anshin never chooses a medicine or
          a dose.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        <input
          className={cn(fieldClass, "w-full")}
          placeholder="Doctor (e.g. Dr. Ananya Rao)"
          value={doctor}
          onChange={(e) => setDoctor(e.target.value)}
        />
        {meds.map((m, i) => (
          <div
            key={i}
            className="flex flex-wrap items-center gap-2 rounded-lg border border-border p-2.5"
          >
            <input
              className={cn(fieldClass, "min-w-40 flex-1")}
              placeholder="Medicine"
              value={m.name}
              onChange={(e) => edit(i, { name: e.target.value })}
            />
            <input
              className={cn(fieldClass, "min-w-40 flex-1")}
              placeholder="Instructions (e.g. after breakfast)"
              value={m.instructions}
              onChange={(e) => edit(i, { instructions: e.target.value })}
            />
            {TIMES.map((t) => (
              <label key={t} className="flex items-center gap-1">
                <input
                  type="checkbox"
                  className="h-4 w-4 accent-[hsl(var(--primary))]"
                  checked={m.times.includes(t)}
                  onChange={() => toggle(i, t)}
                />
                {t}
              </label>
            ))}
            <label className="flex items-center gap-1">
              <input
                type="number"
                min={1}
                max={90}
                className={cn(fieldClass, "w-16")}
                value={m.days}
                onChange={(e) => edit(i, { days: Number(e.target.value) })}
              />
              days
            </label>
            {meds.length > 1 && (
              <Button
                size="sm"
                variant="ghost"
                aria-label="Remove medicine"
                onClick={() => setMeds((ms) => ms.filter((_, j) => j !== i))}
              >
                <Trash2 className="h-4 w-4" />
              </Button>
            )}
          </div>
        ))}
        <textarea
          className={cn(fieldClass, "h-auto w-full py-2")}
          placeholder="Note for the record (not sent)"
          rows={2}
          value={note}
          onChange={(e) => setNote(e.target.value)}
        />
        <div className="flex items-center gap-3">
          <Button
            variant="outline"
            size="sm"
            disabled={meds.length >= 10}
            onClick={() => setMeds((ms) => [...ms, blank()])}
          >
            <Plus className="mr-1 h-4 w-4" /> Medicine
          </Button>
          <Button size="sm" disabled={!valid || saving} onClick={save}>
            {saving ? "Saving…" : "Save and send reminders"}
          </Button>
          {saved && (
            <span className="flex items-center gap-2">
              Journey <Badge variant="outline">{saved.state}</Badge>
              {saved.messages[0]?.queued ? "summary sent on WhatsApp" : "already sent"}
            </span>
          )}
        </div>
        {err && <p className="text-destructive">{err}</p>}
      </CardContent>
    </Card>
  );
}
