import { describe, expect, it } from "vitest";
import { COOKIE_BROWSERS, formatBrowserSpec, parseBrowserSpec } from "../cookies";

describe("cookies browser spec helpers", () => {
  it("parses plain browser names and optional profiles", () => {
    expect(parseBrowserSpec("firefox")).toEqual({ browser: "firefox", profile: "" });
    expect(parseBrowserSpec("chrome:Profile 1")).toEqual({ browser: "chrome", profile: "Profile 1" });
    expect(parseBrowserSpec("EDGE:Default")).toEqual({ browser: "edge", profile: "Default" });
    expect(parseBrowserSpec("")).toEqual({ browser: "chrome", profile: "" });
  });

  it("formats browser specs cleanly with or without profile", () => {
    expect(formatBrowserSpec("firefox", "")).toBe("firefox");
    expect(formatBrowserSpec("chrome", "Profile 1")).toBe("chrome:Profile 1");
    expect(formatBrowserSpec("edge", "   ")).toBe("edge");
    expect(COOKIE_BROWSERS.some((b) => b.value === "firefox")).toBe(true);
  });
});
