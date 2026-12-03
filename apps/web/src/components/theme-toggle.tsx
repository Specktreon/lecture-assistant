"use client";

import { Moon, Sun } from "lucide-react";
import { useTranslations } from "next-intl";
import { useTheme } from "next-themes";
import { useSyncExternalStore } from "react";

import { Button } from "@/components/ui/button";

const subscribe = () => () => {};

/** False during server render and hydration, true afterwards. */
function useHasMounted() {
  return useSyncExternalStore(
    subscribe,
    () => true,
    () => false,
  );
}

export function ThemeToggle() {
  const t = useTranslations("theme");
  const { resolvedTheme, setTheme } = useTheme();
  const mounted = useHasMounted();
  const isDark = resolvedTheme === "dark";
  // The server cannot know the theme, so it renders a neutral label; the specific one
  // appears after hydration. This avoids a hydration mismatch on aria-label/title.
  const label = !mounted ? t("toggle") : isDark ? t("switchToLight") : t("switchToDark");

  return (
    <Button
      variant="ghost"
      size="icon"
      aria-label={label}
      title={label}
      onClick={() => setTheme(isDark ? "light" : "dark")}
    >
      {/* Both icons render; CSS picks one, so server and client markup match. */}
      <Sun aria-hidden="true" className="hidden dark:block" />
      <Moon aria-hidden="true" className="block dark:hidden" />
    </Button>
  );
}
