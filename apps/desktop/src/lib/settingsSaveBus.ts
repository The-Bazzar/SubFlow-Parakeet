/**
 * Lightweight active Settings section save bridge.
 * Allows global Ctrl+S and UnsavedConfirmDialog to trigger & await the active Settings section's save handler.
 */

type SaveHandler = () => Promise<boolean>;

let activeSaver: SaveHandler | null = null;

export function registerSettingsSaver(fn: SaveHandler | null): () => void {
  activeSaver = fn;
  return () => {
    if (activeSaver === fn) activeSaver = null;
  };
}

export async function invokeSettingsSaver(): Promise<boolean> {
  if (!activeSaver) return true;
  return await activeSaver();
}
