import { Protected } from "@/components/auth/protected";
import { MaterialsPage } from "@/components/materials/materials-page";

export default async function MaterialsRoute({
  params,
}: {
  params: Promise<{ lectureId: string }>;
}) {
  const { lectureId } = await params;
  return (
    <Protected>
      <MaterialsPage lectureId={lectureId} />
    </Protected>
  );
}
