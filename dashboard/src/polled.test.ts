import { expect, it, vi } from "vitest";
import { dataStamped, onDataChange } from "./polled";

it("a new stamp makes what is shown be read again, a repeated one does not", () => {
  const read = vi.fn();
  const stop = onDataChange(read);
  dataStamped("1 1");   // the connect of this load
  dataStamped("1 1");   // a reconnect with nothing recorded meanwhile
  expect(read).toHaveBeenCalledTimes(0);
  dataStamped("2 1");
  expect(read).toHaveBeenCalledTimes(1);
  stop();
  dataStamped("3 1");
  expect(read).toHaveBeenCalledTimes(1);
});
