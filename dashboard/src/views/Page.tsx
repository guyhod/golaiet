import type { Component, Opened, Page as PageRows } from "../api";
import { TYPES } from "../components";
import { Frame, Shown } from "../components/Frame";
import { Module } from "../Module";

/** What a focus from a conversation points at on a page: one component, what inside it, and when it was set. */
export type Pointed = { component: string; params: Record<string, unknown>; at: string };

type Props = {
  page: PageRows;
  pointed: Pointed | null;
  enlarged: string | null;
  onEnlarge: (slug: string | null) => void;
  onOpen: (tracker: Opened) => void;
};

/** One page of the dashboard: its components in their order, each in the shared frame. A click on a component's
 *  title opens it large, and one on a tracker's name or figure opens the tracker; a focus from a conversation
 *  scrolls to its component and marks it, and opens it large when that was asked. */
export function Page({ page, pointed, enlarged, onEnlarge, onOpen }: Props) {
  if (!page.components.length) return <p className="empty">Nothing on this page yet. Ask Golaiet to put something on it.</p>;
  const large = page.components.find((component) => component.slug === enlarged);
  const body = (component: Component) => <Body component={component} pointed={pointed?.component === component.slug ? pointed.params : {}} onOpen={onOpen} />;
  return (
    <>
      <div className="page">
        {page.components.map((component) => (
          <Frame key={component.slug} component={component} current={pointed?.component === component.slug ? pointed.at : null} onEnlarge={() => onEnlarge(component.slug)}>
            {body(component)}
          </Frame>
        ))}
      </div>
      {large && (
        <Module wide={false} onClose={() => onEnlarge(null)}>
          <div className="component enlarged">
            <div className="feed-head">
              <h1 dir="auto">{large.title}</h1>
              <button className="close" onClick={() => onEnlarge(null)} aria-label="close">×</button>
            </div>
            <Shown component={large}>{body(large)}</Shown>
          </div>
        </Module>
      )}
    </>
  );
}

function Body({ component, pointed, onOpen }: { component: Component; pointed: Record<string, unknown>; onOpen: (tracker: Opened) => void }) {
  if (component.empty || component.error) return null;   // the frame says so
  const Drawn = TYPES[component.type];
  if (!Drawn) return <p className="muted small">This dashboard cannot draw a component of type {component.type}.</p>;
  const open = (slug: string | null) => {
    const tracker = component.trackers.find((candidate) => candidate.slug === slug);
    return tracker && (() => onOpen(tracker));
  };
  return <Drawn component={component} open={open} pointed={pointed} />;
}
