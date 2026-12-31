import { describe, expect, it } from "vitest";
import type { ExportSubtitleResponse } from "../types";
import {
  applyExportResponseIfCurrent,
  buildFcpxmlExportOptions,
  createExportDialogSession,
  DEFAULT_FCPXML_PRESET_STATE,
  EXPORT_FORMAT_SPECS,
  reconcileExportDialogDocChange,
} from "../../pages/monitor/ExportSubtitleDialog";

function makeExportResp(path: string, startTc = "00:00:00:00"): ExportSubtitleResponse {
  return {
    ok: true,
    format: "fcpxml",
    path,
    filename: path.split("/").pop() || "out.export.fcpxml",
    cue_count: 2,
    bytes: 512,
    timeline: {
      fps_num: 25,
      fps_den: 1,
      fps_label: "25",
      width: 1920,
      height: 1080,
      start_tc: startTc,
      start_tc_seconds: 0,
      source: "explicit",
      vfr_detected: false,
      note: "",
    },
  };
}

describe("ExportSubtitleDialog format specs & P2-A project isolation", () => {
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

  it("builds FCPXML options with fps, resolution, and explicit start_tc when provided", () => {
    expect(buildFcpxmlExportOptions(DEFAULT_FCPXML_PRESET_STATE)).toBeUndefined();
    expect(
      buildFcpxmlExportOptions({ fps: "60", res: "3840x2160", startTc: " 01:00:00:00 " })
    ).toEqual({
      fps: "60",
      width: 3840,
      height: 2160,
      start_tc: "01:00:00:00",
    });
    expect(buildFcpxmlExportOptions({ fps: "25", res: "", startTc: "" })).toEqual({
      fps: "25",
    });
  });

  it("preserves presets when reopening same project but resets to auto-probe when switching projects", () => {
    let session = createExportDialogSession("/projA/ep1.beautified.json");
    session = {
      ...session,
      presets: { fps: "60", res: "3840x2160", startTc: "01:00:00:00" },
    };
    const respA = makeExportResp("/projA/ep1.export.fcpxml", "01:00:00:00");
    const appliedA = applyExportResponseIfCurrent(session, session.docPath, session.generation, "fcpxml", respA);
    expect(appliedA.accepted).toBe(true);
    session = appliedA.session;

    // Reopening on the same project keeps user's chosen presets and export badges
    const sameProject = reconcileExportDialogDocChange(session, "/projA/ep1.beautified.json");
    expect(sameProject).toBe(session);
    expect(sameProject.presets).toEqual({ fps: "60", res: "3840x2160", startTc: "01:00:00:00" });
    expect(sameProject.exportedMap.fcpxml?.path).toBe("/projA/ep1.export.fcpxml");

    // Switching to project B resets FPS/resolution/start_tc to auto-probe and clears exportedMap
    const switchedB = reconcileExportDialogDocChange(session, "/projB/ep2.beautified.json");
    expect(switchedB.docPath).toBe("/projB/ep2.beautified.json");
    expect(switchedB.generation).toBe(session.generation + 1);
    expect(switchedB.presets).toEqual(DEFAULT_FCPXML_PRESET_STATE);
    expect(buildFcpxmlExportOptions(switchedB.presets)).toBeUndefined();
    expect(switchedB.exportedMap).toEqual({});
  });

  it("ignores stale async export responses arriving after switching to another project", () => {
    const sessionA = createExportDialogSession("/projA/ep1.beautified.json");
    const reqDocA = sessionA.docPath;
    const reqGenA = sessionA.generation;

    // User switches to project B while project A export is still in flight
    const sessionB = reconcileExportDialogDocChange(sessionA, "/projB/ep2.beautified.json");
    const lateRespA = makeExportResp("/projA/ep1.export.fcpxml");

    const stale = applyExportResponseIfCurrent(sessionB, reqDocA, reqGenA, "fcpxml", lateRespA);
    expect(stale.accepted).toBe(false);
    expect(stale.session).toBe(sessionB);
    expect(stale.session.exportedMap).toEqual({});

    // Even if user switches back to project A later, the earlier generation's stale response is still rejected
    const backToA = reconcileExportDialogDocChange(sessionB, "/projA/ep1.beautified.json");
    const staleBack = applyExportResponseIfCurrent(backToA, reqDocA, reqGenA, "fcpxml", lateRespA);
    expect(staleBack.accepted).toBe(false);
    expect(staleBack.session.exportedMap).toEqual({});
  });
});
