import * as React from "react";
import { X } from "lucide-react";
import { cn } from "@/lib/utils";

export interface InputProps extends React.InputHTMLAttributes<HTMLInputElement> {
  mono?: boolean;
  leadingIcon?: React.ReactNode;
  clearable?: boolean;
  onClear?: () => void;
}

export const Input = React.forwardRef<HTMLInputElement, InputProps>(
  ({ className, mono, leadingIcon, clearable, onClear, value, ...props }, ref) => {
    const hasVal = value !== undefined && String(value).length > 0;
    return (
      <div className={cn("relative flex items-center w-full", className)}>
        {leadingIcon ? (
          <span className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-subtle flex items-center">
            {leadingIcon}
          </span>
        ) : null}
        <input
          ref={ref}
          value={value}
          className={cn(
            "h-8.5 w-full rounded-[10px] border border-line-strong bg-canvas/85 px-3 text-[13px] text-ink placeholder:text-ink-subtle shadow-[inset_0_1px_2px_rgba(12,19,34,0.04)] outline-none transition-[border-color,background-color,box-shadow] duration-140",
            "hover:border-line-strong focus:border-accent focus:bg-surface-solid focus:ring-2 focus:ring-accent/22 disabled:opacity-50",
            leadingIcon ? "pl-8.5" : "",
            clearable && hasVal ? "pr-7.5" : "",
            mono ? "font-mono text-[12.5px] tabular-nums" : ""
          )}
          {...props}
        />
        {clearable && hasVal && onClear ? (
          <button
            type="button"
            onClick={onClear}
            className="absolute right-2 top-1/2 -translate-y-1/2 rounded-md p-0.5 text-ink-subtle hover:text-ink hover:bg-hover transition-colors cursor-pointer"
            tabIndex={-1}
            aria-label="清空"
          >
            <X className="size-3.5" />
          </button>
        ) : null}
      </div>
    );
  }
);
Input.displayName = "Input";
