import { Protected } from "@/components/auth/protected";
import { CoursePage } from "@/components/courses/course-page";

export default async function CourseRoute({ params }: { params: Promise<{ courseId: string }> }) {
  const { courseId } = await params;
  return (
    <Protected>
      <CoursePage courseId={courseId} />
    </Protected>
  );
}
