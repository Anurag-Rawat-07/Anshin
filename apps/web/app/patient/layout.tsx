import { AppHeader } from "@/components/AppHeader";

/** The patient app keeps the staff navbar, so the demo can always go back. */
export default function PatientLayout({ children }: { children: React.ReactNode }) {
  return (
    <>
      <AppHeader />
      {children}
    </>
  );
}
