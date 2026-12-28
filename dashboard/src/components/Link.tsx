import { hostOf, linkOf } from "../api";

/** An address that a row holds: a link to click, under the name of its site, when it is an https one, and its plain
 *  text when it is anything else. The browser loads nothing from it by itself. */
export function Link({ url }: { url: string }) {
  const to = linkOf(url);
  return to ? <a href={to} target="_blank" rel="noreferrer">{hostOf(to)}</a> : <span>{url}</span>;
}
