import { DashboardPage } from "@/components/analytics/dashboard-page";
import { Protected } from "@/components/auth/protected";

export default function AnalyticsPage() {
  return (
    <Protected role="admin">
      <DashboardPage />
    </Protected>
  );
}
