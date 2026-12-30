import { beforeEach, describe, expect, it } from "vitest";
import { ACCENT_PRESETS, applyThemeAndAccent, MATERIAL_PRESETS, normalizeSurfaceMaterial } from "../theme";

describe("Liquid Glass theme & material system", () => {
  beforeEach(() => {
    document.documentElement.className = "";
    document.documentElement.removeAttribute("data-material");
    document.documentElement.removeAttribute("style");
  });

  it("normalizes surface material values safely with liquid default", () => {
    expect(normalizeSurfaceMaterial(undefined)).toBe("liquid");
    expect(normalizeSurfaceMaterial("invalid")).toBe("liquid");
    expect(normalizeSurfaceMaterial("FROSTED")).toBe("frosted");
    expect(normalizeSurfaceMaterial("solid")).toBe("solid");
    expect(MATERIAL_PRESETS.map((m) => m.key)).toEqual(["liquid", "frosted", "solid"]);
  });

  it("applies dark/light mode, material attribute, and optical accent CSS variables", () => {
    const effDark = applyThemeAndAccent("dark", "violet", null, "liquid");
    expect(effDark).toBe("dark");
    expect(document.documentElement.classList.contains("dark")).toBe(true);
    expect(document.documentElement.dataset.material).toBe("liquid");
    expect(document.documentElement.style.getPropertyValue("--accent")).toBe("#9b8cff");
    expect(document.documentElement.style.getPropertyValue("--accent-rgb")).toBe("155, 140, 255");
    expect(document.documentElement.style.getPropertyValue("--ambient-1")).not.toContain(", 0.000)");

    const effLight = applyThemeAndAccent("light", "google_blue", null, "solid");
    expect(effLight).toBe("light");
    expect(document.documentElement.classList.contains("dark")).toBe(false);
    expect(document.documentElement.dataset.material).toBe("solid");
    expect(document.documentElement.style.getPropertyValue("--ambient-1")).toContain(", 0.000)");
  });

  it("supports Windows system accent override and retains backward-compatible preset keys", () => {
    expect(ACCENT_PRESETS.map((p) => p.key)).toEqual([
      "google_blue",
      "teal",
      "terracotta",
      "sage",
      "violet",
      "slate",
      "system",
    ]);
    applyThemeAndAccent("light", "system", "#2288ee", "frosted");
    expect(document.documentElement.style.getPropertyValue("--accent")).toBe("#2288ee");
    expect(document.documentElement.dataset.material).toBe("frosted");
  });
});
