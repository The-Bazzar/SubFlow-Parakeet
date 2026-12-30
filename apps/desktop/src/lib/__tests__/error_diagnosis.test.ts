import { describe, expect, it } from "vitest";
import { diagnoseJobFailure } from "@/lib/errorDiagnosis";
import type { LogLine } from "@/lib/types";

function makeLog(text: string, level = "ERROR", index = 0): LogLine {
  return { index, raw: text, text, level };
}

describe("diagnoseJobFailure", () => {
  it("detects YouTube 403 / bot verification errors with cookies and yt-dlp actions", () => {
    const res = diagnoseJobFailure("yt-dlp exited with code 1", [
      makeLog("ERROR: [youtube] Sign in to confirm you're not a bot. This helps protect our community."),
    ]);
    expect(res?.category).toBe("youtube_auth");
    expect(res?.actions.map((a) => a.id)).toEqual(["open_download_cookies", "open_env_tools"]);
  });

  it("detects API authentication and missing key errors", () => {
    const res = diagnoseJobFailure("openai.AuthenticationError: Error code: 401 - Incorrect API key provided");
    expect(res?.category).toBe("api_auth");
    expect(res?.actions[0]?.id).toBe("open_env_api");
  });

  it("detects out-of-disk-space errors with workspace picker action", () => {
    const res = diagnoseJobFailure("OSError: [Errno 28] No space left on device");
    expect(res?.category).toBe("disk_space");
    expect(res?.actions[0]?.id).toBe("pick_workspace");
    expect(res?.hint).toContain("HF_HOME");
  });

  it("detects network / HuggingFace / proxy timeout errors", () => {
    const res = diagnoseJobFailure("Pipeline stage failed", [
      makeLog("requests.exceptions.ConnectTimeout: HTTPSConnectionPool(host='huggingface.co', port=443): Read timed out."),
    ]);
    expect(res?.category).toBe("network_proxy");
    expect(res?.actions[0]?.id).toBe("open_download_proxy");
  });

  it("returns null for unrecognized failures", () => {
    expect(diagnoseJobFailure("ValueError: malformed segment index 99", [])).toBeNull();
    expect(diagnoseJobFailure("", [])).toBeNull();
  });

  it("prioritizes YouTube 403 over generic network hints when both appear", () => {
    const res = diagnoseJobFailure("HTTP Error 403: Forbidden", [
      makeLog("Connection reset by peer", "WARNING", 0),
      makeLog("ERROR: unable to download video data: HTTP Error 403: Forbidden", "ERROR", 1),
    ]);
    expect(res?.category).toBe("youtube_auth");
  });
});
