import type { BodyProps } from "./Frame";

/** Words as they were written, with their line breaks and no markup. */
export function TextBody({ component }: BodyProps) {
  return <p className="words" dir="auto">{(component.data as { text: string }).text}</p>;
}
