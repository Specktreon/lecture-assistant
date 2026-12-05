import { Protected } from "@/components/auth/protected";
import { JoinCourseForm } from "@/components/courses/join-course-form";

/** Join link a teacher shares: the code is filled in, the student confirms. */
export default async function JoinRoute({ params }: { params: Promise<{ code: string }> }) {
  const { code } = await params;
  return (
    <Protected role="student">
      <div className="max-w-xl">
        <JoinCourseForm defaultCode={decodeURIComponent(code).slice(0, 20)} />
      </div>
    </Protected>
  );
}
