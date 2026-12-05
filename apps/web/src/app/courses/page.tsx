import { Protected } from "@/components/auth/protected";
import { MyCourses } from "@/components/courses/my-courses";

export default function CoursesPage() {
  return (
    <Protected>
      <MyCourses />
    </Protected>
  );
}
