import { Protected } from "@/components/auth/protected";
import { TranscriptPage } from "@/components/transcript/transcript-page";

export default async function TranscriptRoute({
  params,
}: {
  params: Promise<{ lectureId: string }>;
}) {
  const { lectureId } = await params;
  return (
    <Protected>
      <TranscriptPage lectureId={lectureId} />
    </Protected>
  );
}
