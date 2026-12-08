import { Protected } from "@/components/auth/protected";
import { RecorderSelector } from "@/components/recorder/recorder-selector";

export default function RecorderRoute() {
  return (
    <Protected>
      <RecorderSelector />
    </Protected>
  );
}
