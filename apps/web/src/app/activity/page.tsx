import { ActivityPage } from "@/components/analytics/activity-page";
import { Protected } from "@/components/auth/protected";

export default function MyActivityPage() {
  return (
    <Protected>
      <ActivityPage />
    </Protected>
  );
}
