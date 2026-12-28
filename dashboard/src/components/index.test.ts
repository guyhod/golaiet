import { expect, it } from "vitest";
import { TYPES } from "./index";

it("draws every type that has a file here, and nothing else", () => {
  // A type's file is named as the type, in lower case; the frame is not a type.
  const files = Object.keys(import.meta.glob("./*.tsx")).map((path) => path.slice(2, -4)).filter((name) => name === name.toLowerCase());
  expect(Object.keys(TYPES).sort()).toEqual(files.sort());
});
