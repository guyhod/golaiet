import { useEffect, useRef } from "react";
import type { ReactNode } from "react";
import type { Component } from "../api";

/** What every type's file is given: the component as the server drew it, a way to open one of its trackers,
 *  and what a focus points at inside it (empty when the focus is elsewhere). */
export type BodyProps = { component: Component; open: (slug: string) => void; pointed: Record<string, unknown> };

/** What every component has, whatever its type: its title, its size on the page, what is said when there is
 *  nothing to show or when it cannot be drawn, and the mark and the scroll when a focus points at it (`current`
 *  is that focus's time, so a second focus on the same component scrolls again). The type draws only `children`. */
export function Frame({ component, current, onEnlarge, children }: { component: Component; current: string | null; onEnlarge: () => void; children: ReactNode }) {
  const element = useRef<HTMLElement>(null);
  useEffect(() => {
    if (current) element.current?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [current]);
  return (
    <section ref={element} className={`component w-${component.width} h-${component.height}`} aria-label={component.title} aria-current={current ? "true" : undefined}>
      <h2 dir="auto"><button onClick={onEnlarge}>{component.title}</button></h2>
      <Shown component={component}>{children}</Shown>
    </section>
  );
}

/** The inside of a frame: the type's drawing, or the sentence that stands in for it. */
export function Shown({ component, children }: { component: Component; children: ReactNode }) {
  if (component.error) return <p className="muted small">This component cannot be drawn: {component.error}</p>;
  if (component.empty) return <p className="muted small">Nothing recorded yet. It fills after the tracker's next run.</p>;
  return <div className="body">{children}</div>;
}
