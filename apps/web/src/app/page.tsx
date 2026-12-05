import { Protected } from "@/components/auth/protected";
import { Dashboard } from "@/components/dashboard/dashboard";

export default function HomePage() {
  return (
    <Protected>
      <Dashboard />
    </Protected>
  );
}
