import StaffShell from "../staff/StaffShell";

export default function SalesPersonLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <StaffShell role="sales-person">{children}</StaffShell>;
}
