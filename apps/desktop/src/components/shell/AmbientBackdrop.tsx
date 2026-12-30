import * as React from "react";

/**
 * L0 Studio Atmospheric Backdrop:
 * Pure multi-stop CSS radial gradients (zero SVG feTurbulence, zero CSS filter: blur)
 * so translucent Liquid Glass layers refract rich studio light & depth at ~0ms GPU cost.
 */
export const AmbientBackdrop = React.memo(function AmbientBackdrop() {
  return (
    <div
      aria-hidden="true"
      className="pointer-events-none fixed inset-0 z-0 overflow-hidden select-none"
      style={{ contain: "strict" }}
    >
      {/* Unified studio tonal mesh + soft top optical bloom behind the floating nav island */}
      <div
        className="absolute inset-0 transition-opacity duration-300"
        style={{
          background: [
            "radial-gradient(ellipse 42% 24% at 50% -4%, var(--ambient-1) 0%, transparent 74%)",
            "radial-gradient(ellipse 68% 58% at 14% 8%, var(--ambient-1) 0%, transparent 66%)",
            "radial-gradient(ellipse 62% 54% at 88% 88%, var(--ambient-2) 0%, transparent 68%)",
            "radial-gradient(ellipse 46% 40% at 54% 18%, var(--ambient-3) 0%, transparent 72%)",
          ].join(", "),
        }}
      />
    </div>
  );
});
