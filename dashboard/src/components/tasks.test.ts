import { expect, it } from "vitest";
import { directionOf } from "./option";

it("runs by the first letter, past digits and marks", () => {
  expect(directionOf("משימות")).toBe("rtl");
  expect(directionOf("3. משימות for today")).toBe("rtl");
  expect(directionOf("Tasks של היום")).toBe("ltr");
  expect(directionOf("")).toBe("ltr");
});
