import { CourseAnalyticsPage } from "@/components/analytics/course-analytics-page";
import { Protected } from "@/components/auth/protected";

export default async function CourseAnalyticsRoute({
  params,
}: {
  params: Promise<{ courseId: string }>;
}) {
  const { courseId } = await params;
  return (
    <Protected>
      <CourseAnalyticsPage courseId={courseId} />
    </Protected>
  );
}
