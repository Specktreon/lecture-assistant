import { Protected } from "@/components/auth/protected";
import { LecturePage } from "@/components/courses/lecture-page";

export default async function LectureRoute({ params }: { params: Promise<{ lectureId: string }> }) {
  const { lectureId } = await params;
  return (
    <Protected>
      <LecturePage lectureId={lectureId} />
    </Protected>
  );
}
