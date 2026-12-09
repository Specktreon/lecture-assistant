"use client";

import { useTranslations } from "next-intl";
import { useId, useState } from "react";

export interface Bar {
  key: string;
  label: string; // axis and tooltip label, e.g. "2 Dec"
  value: number;
}

const WIDTH = 320;
const HEIGHT = 140;
const TOP = 12;
const BOTTOM = 22;
const LEFT = 30;
const GAP = 2; // surface gap between adjacent bars
const RADIUS = 4;

/** Round up to 1, 2 or 5 times a power of ten, so the top gridline reads cleanly. */
export function niceMax(value: number): number {
  if (value <= 0) return 1;
  const power = 10 ** Math.floor(Math.log10(value));
  const step = [1, 2, 5, 10].find((m) => m * power >= value) ?? 10;
  return step * power;
}

/** A bar whose top corners are rounded and whose base sits square on the baseline. */
function barPath(x: number, y: number, width: number, height: number): string {
  const r = Math.min(RADIUS, width / 2, height);
  return [
    `M${x},${y + height}`,
    `V${y + r}`,
    `Q${x},${y} ${x + r},${y}`,
    `H${x + width - r}`,
    `Q${x + width},${y} ${x + width},${y + r}`,
    `V${y + height}`,
    "Z",
  ].join(" ");
}

/** One measure over time: thin bars, a recessive grid, a tooltip on hover or focus,
 * and the same numbers as a table (dataviz skill: single series, no legend). */
export function BarChart({
  title,
  bars,
  period = "week",
  format = (value) => String(value),
}: {
  title: string;
  bars: Bar[];
  period?: "week" | "day";
  format?: (value: number) => string;
}) {
  const t = useTranslations("analytics");
  const titleId = useId();
  const [active, setActive] = useState<number | null>(null);
  const max = niceMax(Math.max(0, ...bars.map((bar) => bar.value)));
  const plotWidth = WIDTH - LEFT;
  const plotHeight = HEIGHT - TOP - BOTTOM;
  const slot = bars.length ? plotWidth / bars.length : plotWidth;
  const barWidth = Math.max(2, Math.min(24, slot - GAP));
  const y = (value: number) => TOP + plotHeight - (value / max) * plotHeight;
  const shown = active === null ? null : bars[active];

  return (
    <figure className="flex flex-col gap-2 rounded-lg border bg-card p-4" aria-labelledby={titleId}>
      <figcaption id={titleId} className="text-sm font-medium">
        {title}
      </figcaption>
      <div className="relative">
        <svg
          viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
          className="h-auto w-full overflow-visible"
          role="group"
          aria-labelledby={titleId}
          onMouseLeave={() => setActive(null)}
        >
          {[0, max / 2, max].map((tick) => (
            <g key={tick} aria-hidden="true">
              <line
                x1={LEFT}
                x2={WIDTH}
                y1={y(tick)}
                y2={y(tick)}
                className={tick === 0 ? "stroke-muted-foreground" : "stroke-border"}
                strokeWidth={1}
              />
              <text
                x={LEFT - 6}
                y={y(tick)}
                dy="0.32em"
                textAnchor="end"
                className="fill-muted-foreground text-[10px]"
              >
                {format(tick)}
              </text>
            </g>
          ))}
          {bars.map((bar, index) => {
            const x = LEFT + index * slot + (slot - barWidth) / 2;
            const height = Math.max(0, TOP + plotHeight - y(bar.value));
            return (
              <g
                key={bar.key}
                tabIndex={0}
                role="img"
                aria-label={`${bar.label}: ${format(bar.value)}`}
                className="outline-none focus-visible:[&>rect]:stroke-ring focus-visible:[&>rect]:stroke-2"
                onMouseEnter={() => setActive(index)}
                onFocus={() => setActive(index)}
                onBlur={() => setActive(null)}
              >
                {/* The hit target is the whole column, wider and taller than the bar. */}
                <rect
                  x={LEFT + index * slot}
                  y={TOP}
                  width={slot}
                  height={plotHeight}
                  fill="transparent"
                />
                {height > 0 && (
                  <path
                    d={barPath(x, y(bar.value), barWidth, height)}
                    className={
                      active === null || active === index ? "fill-chart" : "fill-chart opacity-40"
                    }
                  />
                )}
              </g>
            );
          })}
          {bars.length > 0 && (
            <g aria-hidden="true" className="fill-muted-foreground text-[10px]">
              <text x={LEFT} y={HEIGHT - 6}>
                {bars[0]!.label}
              </text>
              {bars.length > 1 && (
                <text x={WIDTH} y={HEIGHT - 6} textAnchor="end">
                  {bars[bars.length - 1]!.label}
                </text>
              )}
            </g>
          )}
        </svg>
        {shown && (
          <div
            aria-hidden="true"
            className="pointer-events-none absolute top-0 right-0 rounded-md border bg-background px-2 py-1 text-xs shadow-sm"
          >
            <span className="text-muted-foreground">{shown.label}</span>{" "}
            <span className="font-medium">{format(shown.value)}</span>
          </div>
        )}
      </div>
      <details className="text-sm">
        <summary className="cursor-pointer text-muted-foreground focus-visible:outline-2 focus-visible:outline-ring">
          {t("showTable")}
        </summary>
        <table className="mt-2 w-full text-left">
          <thead>
            <tr>
              <th scope="col" className="font-medium">
                {t(period)}
              </th>
              <th scope="col" className="text-right font-medium">
                {title}
              </th>
            </tr>
          </thead>
          <tbody>
            {bars.map((bar) => (
              <tr key={bar.key}>
                <td>{bar.label}</td>
                <td className="text-right tabular-nums">{format(bar.value)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  );
}
