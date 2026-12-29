import { describe, expect, it } from "vitest";
import { EXPORT_FORMAT_SPECS } from "../../pages/monitor/ExportSubtitleDialog";

describe("ExportSubtitleDialog format specs", () => {
  it("documents all seven backend export formats with scenarios and previews", () => {
    const ids = EXPORT_FORMAT_SPECS.map((s) => s.id);
    expect(ids).toEqual([
      "vtt",
      "srt_bilingual",
      "srt_target",
      "fcpxml",
      "csv",
      "txt_bilingual",
      "markdown",
    ]);
    for (const spec of EXPORT_FORMAT_SPECS) {
      expect(spec.title.length).toBeGreaterThan(2);
      expect(spec.ext.startsWith(".export.")).toBe(true);
      expect(spec.badge.length).toBeGreaterThan(1);
      expect(spec.scene.length).toBeGreaterThan(10);
      expect(spec.preview.length).toBeGreaterThan(10);
    }
  });
});
