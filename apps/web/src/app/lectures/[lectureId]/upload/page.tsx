import { Protected } from "@/components/auth/protected";
import { UploadPage } from "@/components/uploads/upload-page";

export default async function UploadRecordingRoute({
  params,
}: {
  params: Promise<{ lectureId: string }>;
}) {
  const { lectureId } = await params;
  return (
    <Protected>
      <UploadPage lectureId={lectureId} />
    </Protected>
  );
}
