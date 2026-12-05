import { UsersAdmin } from "@/components/admin/users-admin";
import { Protected } from "@/components/auth/protected";

export default function AdminUsersPage() {
  return (
    <Protected role="admin">
      <UsersAdmin />
    </Protected>
  );
}
