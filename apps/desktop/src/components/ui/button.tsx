import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const buttonVariants = cva(
  "inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-xl text-[13px] font-medium transition-[background-color,border-color,color,transform,box-shadow,filter] duration-120 ease-[cubic-bezier(0.2,0,0,1)] active:scale-[0.975] disabled:pointer-events-none disabled:opacity-45 select-none cursor-pointer outline-none focus-visible:ring-2 focus-visible:ring-accent/45",
  {
    variants: {
      variant: {
        primary:
          "sf-glass-btn-primary disabled:opacity-100 disabled:bg-subtle disabled:bg-none disabled:text-ink-subtle disabled:shadow-none disabled:border disabled:border-line",
        tonal:
          "bg-accent-soft text-accent-ink border border-accent/25 shadow-[inset_0_1px_0_var(--glass-rim-soft)] hover:bg-accent/18 hover:border-accent/35",
        outline:
          "sf-glass-btn-glass text-ink hover:bg-subtle/90",
        ghost:
          "bg-transparent text-ink-muted hover:text-ink hover:bg-subtle/85",
        danger:
          "bg-danger text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.28),0_2px_10px_-2px_rgba(217,45,32,0.35)] hover:brightness-108",
        dangerGhost:
          "bg-danger-soft text-danger border border-danger/25 hover:bg-danger/20",
      },
      size: {
        xs: "h-7 px-2.5 text-xs rounded-lg",
        sm: "h-8 px-3 text-[12.5px] rounded-[10px]",
        md: "h-9 px-3.5 text-[13px] rounded-xl",
        lg: "h-10.5 px-4.5 text-[13.5px] rounded-xl",
        icon: "size-8.5 p-0 rounded-[10px]",
        iconSm: "size-7 p-0 rounded-lg",
      },
    },
    defaultVariants: {
      variant: "outline",
      size: "sm",
    },
  }
);

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {}

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, type = "button", ...props }, ref) => (
    <button
      ref={ref}
      type={type}
      className={cn(buttonVariants({ variant, size }), className)}
      {...props}
    />
  )
);
Button.displayName = "Button";
