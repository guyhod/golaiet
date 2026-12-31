import { afterEach, describe, expect, it, vi } from "vitest";
import { csrfToken, formatWhen, getJson, hostOf, linkOf } from "./api";

describe("getJson", () => {
  afterEach(() => vi.unstubAllGlobals());
  const answered = (status: number) => {
    const assign = vi.fn();
    vi.stubGlobal("fetch", async () => new Response("{}", { status }));
    vi.stubGlobal("window", { location: { pathname: "/life", search: "?a=1&b=2", assign } });
    return assign;
  };
  it("goes to the login when nobody is signed in, and comes back to the same address", async () => {
    const assign = answered(401);
    void getJson("/api/trackers");
    await vi.waitFor(() => expect(assign).toHaveBeenCalledWith("/admin/login/?next=%2Flife%3Fa%3D1%26b%3D2"));
  });
  it("stays, with an error, when the user may not read or the server fails", async () => {
    for (const status of [403, 500]) {
      const assign = answered(status);
      await expect(getJson("/api/trackers")).rejects.toThrow();
      expect(assign).not.toHaveBeenCalled();
    }
  });
});

describe("formatWhen", () => {
  it("shows a dash for a missing time", () => {
    expect(formatWhen(null)).toBe("—");
    expect(formatWhen(undefined)).toBe("—");
  });
  it("renders day, month and time for a real one", () => {
    expect(formatWhen("2026-10-08T07:30:00Z")).toMatch(/8/);
  });
});

describe("hostOf", () => {
  it("drops the scheme, path and www", () => {
    expect(hostOf("https://www.reuters.com/world/x")).toBe("reuters.com");
  });
  it("returns an unparseable source as written", () => {
    expect(hostOf("telegram voice note")).toBe("telegram voice note");
  });
});

describe("linkOf", () => {
  it("follows an https address and no other", () => {
    expect(linkOf("https://news.example/a")).toBe("https://news.example/a");
    for (const url of ["http://news.example/a", "javascript:alert(1)", "data:text/html,x", "news.example/a", ""]) expect(linkOf(url)).toBeNull();
  });
});

describe("csrfToken", () => {
  it("is found among the cookies, and is empty when there is none", () => {
    expect(csrfToken("a=1; csrftoken=abc123; b=2")).toBe("abc123");
    expect(csrfToken("notcsrftoken=x")).toBe("");
  });
});
