import { Protected } from "@/components/auth/protected";
import { RecorderPage } from "@/components/recorder/recorder-page";

export default async function RecordLectureRoute({
  params,
}: {
  params: Promise<{ lectureId: string }>;
}) {
  const { lectureId } = await params;
  return (
    <Protected>
      <RecorderPage lectureId={lectureId} />
    </Protected>
  );
}
