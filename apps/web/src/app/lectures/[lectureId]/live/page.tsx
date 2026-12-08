import { Protected } from "@/components/auth/protected";
import { LiveLecturePage } from "@/components/live/live-page";

export default async function LiveLectureRoute({
  params,
}: {
  params: Promise<{ lectureId: string }>;
}) {
  const { lectureId } = await params;
  return (
    <Protected>
      <LiveLecturePage lectureId={lectureId} />
    </Protected>
  );
}
