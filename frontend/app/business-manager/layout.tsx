import StaffShell from "../staff/StaffShell";

export default function BusinessManagerLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <StaffShell role="business-manager">{children}</StaffShell>;
}
