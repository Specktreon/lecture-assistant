import { cn } from "@/lib/utils";

/** Inline message. Errors are announced (role=alert); notices politely (role=status). */
export function Alert({
  tone = "info",
  children,
  className,
}: {
  tone?: "info" | "error" | "success";
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div
      role={tone === "error" ? "alert" : "status"}
      className={cn(
        "rounded-md border px-4 py-3 text-sm",
        tone === "error" && "border-destructive text-destructive",
        tone === "success" && "border-status-approved bg-status-approved-bg text-status-approved",
        tone === "info" && "bg-muted",
        className,
      )}
    >
      {children}
    </div>
  );
}
