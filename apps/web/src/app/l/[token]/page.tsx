import { Protected } from "@/components/auth/protected";
import { LectureLink } from "@/components/courses/lecture-page";

export default async function LectureLinkRoute({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  return (
    <Protected>
      <LectureLink token={token} />
    </Protected>
  );
}
