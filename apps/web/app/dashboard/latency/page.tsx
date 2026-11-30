import { redirect } from "next/navigation";

/**
 * Latency is hidden for now: with no LLM key there is no model reply to time, so the
 * numbers would not mean much. The api still records stage timings
 * (/api/dashboard/latency) and components/LatencyPanel.tsx can show them again.
 */
export default function LatencyPage() {
  redirect("/dev");
}
