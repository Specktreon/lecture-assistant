import { CoursesAdmin } from "@/components/admin/courses-admin";
import { Protected } from "@/components/auth/protected";

export default function AdminCoursesPage() {
  return (
    <Protected role="admin">
      <CoursesAdmin />
    </Protected>
  );
}
