import { Protected } from "@/components/auth/protected";
import { EditLecture } from "@/components/courses/lecture-form";

export default async function EditLectureRoute({
  params,
}: {
  params: Promise<{ lectureId: string }>;
}) {
  const { lectureId } = await params;
  return (
    <Protected>
      <EditLecture lectureId={lectureId} />
    </Protected>
  );
}
