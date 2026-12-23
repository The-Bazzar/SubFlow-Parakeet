import { describe, expect, it } from "vitest";
import { SubFlowApiClient } from "@/lib/api";
import { useMonitorStore } from "@/stores/useMonitorStore";

describe("SubFlowApiClient.mediaStreamUrl", () => {
  it("appends transcode, start, and reload nonce cleanly for MKV preview seeking", () => {
    const client = new SubFlowApiClient("http://127.0.0.1:8765", "tok123");
    const initial = client.mediaStreamUrl("F:\\video\\demo.mkv", true, 0, 0);
    expect(initial).toContain("transcode=1");
    expect(initial).not.toContain("start=");
    expect(initial).not.toContain("_s=");

    const firstSeek = client.mediaStreamUrl("F:\\video\\demo.mkv", true, 139.4, 1);
    const samePosRetry = client.mediaStreamUrl("F:\\video\\demo.mkv", true, 139.4, 2);
    expect(firstSeek).toContain("start=139.400");
    expect(firstSeek).toContain("_s=1");
    expect(samePosRetry).toContain("start=139.400");
    expect(samePosRetry).toContain("_s=2");
    expect(samePosRetry).not.toBe(firstSeek);
  });

  it("omits reload nonce for native non-transcoded streams", () => {
    const client = new SubFlowApiClient("http://127.0.0.1:8765", "tok123");
    const url = client.mediaStreamUrl("F:\\video\\demo.mp4", false, 0, 5);
    expect(url).not.toContain("transcode=1");
    expect(url).not.toContain("_s=");
  });
});

describe("useMonitorStore cue playback requests", () => {
  it("supports explicit autoPlay=true on requestSeek and bumps seq on repeated cue clicks", () => {
    const store = useMonitorStore.getState();
    store.requestSeek(139.4, true);
    const first = useMonitorStore.getState().seekRequest;
    expect(first?.time).toBe(139.4);
    expect(first?.autoPlay).toBe(true);

    store.requestSeek(139.4);
    const second = useMonitorStore.getState().seekRequest;
    expect(second?.time).toBe(139.4);
    expect(second?.autoPlay).toBeUndefined();
    expect((second?.seq ?? 0) > (first?.seq ?? 0)).toBe(true);
  });

  it("bumps playWindow.seq when re-auditioning the same cue range", () => {
    const store = useMonitorStore.getState();
    store.playCueRange("37::ev1", 139.4, 141.5, false);
    const w1 = useMonitorStore.getState().playWindow;
    store.playCueRange("37::ev1", 139.4, 141.5, false);
    const w2 = useMonitorStore.getState().playWindow;
    expect(w1?.start).toBe(139.4);
    expect(w1?.end).toBe(141.5);
    expect((w2?.seq ?? 0) > (w1?.seq ?? 0)).toBe(true);
  });
});
