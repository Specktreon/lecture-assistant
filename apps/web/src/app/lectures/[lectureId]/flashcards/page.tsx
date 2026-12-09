import { Protected } from "@/components/auth/protected";
import { StudyPage } from "@/components/materials/study-page";

export default async function StudyRoute({ params }: { params: Promise<{ lectureId: string }> }) {
  const { lectureId } = await params;
  return (
    <Protected>
      <StudyPage lectureId={lectureId} />
    </Protected>
  );
}
