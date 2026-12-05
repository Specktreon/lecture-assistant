import { AuditLog } from "@/components/admin/audit-log";
import { Protected } from "@/components/auth/protected";

export default function AuditLogPage() {
  return (
    <Protected role="admin">
      <AuditLog />
    </Protected>
  );
}
