import { useEffect, useRef } from "react";
import type { ReactNode } from "react";
import type { Component } from "../api";
import { formatDay } from "../api";

/** What every type's file is given: the component as the server drew it, a way to open a tracker (nothing for a
 *  row that is not about one), and what a focus points at inside it (empty when the focus is elsewhere). */
export type BodyProps = { component: Component; open: (slug: string | null) => (() => void) | undefined; pointed: Record<string, unknown> };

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

/** The inside of a frame: the type's drawing with what its reader has to know of the source, or the sentence that
 *  stands in for it. */
export function Shown({ component, children }: { component: Component; children: ReactNode }) {
  if (component.error) return <p className="muted small">This component cannot be drawn: {component.error}</p>;
  return (
    <>
      {component.empty ? <p className="muted small">Nothing recorded yet. It fills by itself when there is.</p> : <div className="body">{children}</div>}
      {component.written_at && <p className="muted small">Written by Golaiet on {formatDay(component.written_at)}; it does not update by itself.</p>}
      {component.more && <p className="muted small">There is more than is shown here.</p>}
      {component.missing.length > 0 && <p className="muted small">No longer tracked: {component.missing.join(", ")}</p>}
    </>
  );
}

/** A name that opens its tracker, or the plain name when it is not a tracker's. */
export function Name({ children, onOpen }: { children: ReactNode; onOpen: (() => void) | undefined }) {
  return onOpen ? <button onClick={onOpen} dir="auto">{children}</button> : <span dir="auto">{children}</span>;
}
