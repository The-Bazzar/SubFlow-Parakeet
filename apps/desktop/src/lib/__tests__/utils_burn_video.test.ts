import { describe, expect, it } from "vitest";
import { pickBurnVideoPath } from "../utils";

describe("pickBurnVideoPath", () => {
  it("prefers original video over edit and burned copies", () => {
    const videos = [
      { path: "F:/videos/demo/demo.mkv", role: "edit" },
      { path: "F:/videos/demo/demo.original.mkv", role: "original" },
      { path: "F:/videos/demo/burned.mkv", role: "burned" },
    ];
    expect(pickBurnVideoPath(videos, "F:/videos/demo/demo.mkv")).toBe("F:/videos/demo/demo.original.mkv");
  });

  it("falls back to edit video when original is missing", () => {
    const videos = [
      { path: "F:/videos/demo/burned.mkv", role: "burned" },
      { path: "F:/videos/demo/demo.mkv", role: "edit" },
    ];
    expect(pickBurnVideoPath(videos, null)).toBe("F:/videos/demo/demo.mkv");
  });

  it("uses fallback string when videos list is empty", () => {
    expect(pickBurnVideoPath([], "F:/videos/demo/raw.mp4")).toBe("F:/videos/demo/raw.mp4");
  });
});
