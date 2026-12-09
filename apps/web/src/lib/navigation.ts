import {
  BarChart3,
  BookOpen,
  Home,
  Mic,
  Activity,
  ScrollText,
  Settings,
  Users,
  GraduationCap,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";

export type Role = "student" | "teacher" | "admin";

export type NavKey =
  | "home"
  | "myCourses"
  | "flashcards"
  | "myActivity"
  | "reviewQueue"
  | "recorder"
  | "users"
  | "courses"
  | "analytics"
  | "systemStatus"
  | "auditLog"
  | "settings";

export interface NavItem {
  key: NavKey;
  href: string;
  icon: LucideIcon;
  roles: readonly Role[];
}

const everyone: readonly Role[] = ["student", "teacher", "admin"];

/**
 * Sidebar entries per blueprint section 10. Order here is display order.
 * Admins see everything (they may also teach). Only screens that exist are listed:
 * the flashcards overview, the review queue and system status are not built yet
 * (their keys stay so they can return without new messages).
 */
export const NAV_ITEMS: readonly NavItem[] = [
  { key: "home", href: "/", icon: Home, roles: everyone },
  { key: "myCourses", href: "/courses", icon: BookOpen, roles: everyone },
  { key: "myActivity", href: "/activity", icon: Activity, roles: ["student", "admin"] },
  { key: "recorder", href: "/recorder", icon: Mic, roles: ["teacher", "admin"] },
  { key: "users", href: "/admin/users", icon: Users, roles: ["admin"] },
  { key: "courses", href: "/admin/courses", icon: GraduationCap, roles: ["admin"] },
  { key: "analytics", href: "/admin/analytics", icon: BarChart3, roles: ["admin"] },
  { key: "auditLog", href: "/admin/audit-log", icon: ScrollText, roles: ["admin"] },
  { key: "settings", href: "/settings", icon: Settings, roles: everyone },
];

/** Items visible to a user holding any of `roles`. No roles means no items. */
export function navForRoles(roles: readonly Role[]): NavItem[] {
  return NAV_ITEMS.filter((item) => item.roles.some((role) => roles.includes(role)));
}
