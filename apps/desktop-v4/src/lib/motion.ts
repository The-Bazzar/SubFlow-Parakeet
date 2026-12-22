/**
 * Big-Tech Desktop Motion Design System
 * Synthesizes Apple HIG critically-damped springs, Material 3 Standard Easing,
 * and Linear / Raycast snappy Expo-Out curves. GPU-composited properties only.
 */

import type { Transition } from "framer-motion";

export const EASE = {
  /** Material 3 Standard — crisp micro-interactions */
  standard: [0.2, 0, 0, 1] as const,
  /** Linear / Raycast Expo-Out — zero-sink floating menus & popovers */
  expoOut: [0.16, 1, 0.3, 1] as const,
  /** Smooth decelerate — slide-in toasts & drawers */
  quintOut: [0.22, 1, 0.36, 1] as const,
} as const;

export const MOTION = {
  /** Micro press & state transitions */
  micro: {
    duration: 0.11,
    ease: EASE.standard,
  } satisfies Transition,

  /** Critically damped Apple-style spring for active nav pill, segmented controls & switches */
  springSnappy: {
    type: "spring",
    stiffness: 460,
    damping: 34,
    mass: 0.8,
  } satisfies Transition,

  /** Smooth modal / command-palette entrance */
  modal: {
    type: "spring",
    stiffness: 420,
    damping: 32,
    mass: 0.85,
  } satisfies Transition,

  /** Subtle directional page transition (never delays interaction) */
  page: {
    duration: 0.16,
    ease: EASE.standard,
  } satisfies Transition,

  /** Backdrop fade */
  backdrop: {
    duration: 0.15,
    ease: EASE.standard,
  } satisfies Transition,

  /** Toast slide-in/out */
  toast: {
    duration: 0.22,
    ease: EASE.quintOut,
  } satisfies Transition,
} as const;

export const PAGE_VARIANTS = {
  initial: { opacity: 0, y: 6 },
  animate: { opacity: 1, y: 0 },
  exit: { opacity: 0, y: -4 },
};

export const MODAL_VARIANTS = {
  initial: { opacity: 0, scale: 0.96, y: 6 },
  animate: { opacity: 1, scale: 1, y: 0 },
  exit: { opacity: 0, scale: 0.97, y: 4 },
};
