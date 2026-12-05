import { Protected } from "@/components/auth/protected";
import { NewLecture } from "@/components/courses/lecture-form";

export default async function NewLectureRoute({
  params,
}: {
  params: Promise<{ courseId: string }>;
}) {
  const { courseId } = await params;
  return (
    <Protected>
      <NewLecture courseId={courseId} />
    </Protected>
  );
}
