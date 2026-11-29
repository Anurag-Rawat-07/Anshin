import { AppHeader } from "@/components/AppHeader";
import { EscalationAlerts } from "@/components/EscalationAlerts";

export default function StaffLayout({ children }: { children: React.ReactNode }) {
  return (
    <>
      <AppHeader />
      <EscalationAlerts />
      <main className="mx-auto max-w-7xl px-4 py-6">{children}</main>
    </>
  );
}
