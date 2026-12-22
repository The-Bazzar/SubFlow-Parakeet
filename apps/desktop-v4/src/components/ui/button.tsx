import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const buttonVariants = cva(
  "inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-lg text-[13px] font-medium transition-[background-color,border-color,color,transform,box-shadow] duration-110 ease-[cubic-bezier(0.2,0,0,1)] active:scale-[0.975] disabled:pointer-events-none disabled:opacity-45 select-none cursor-pointer outline-none focus-visible:ring-2 focus-visible:ring-accent/40",
  {
    variants: {
      variant: {
        primary:
          "bg-accent text-accent-fg shadow-xs hover:brightness-108 active:brightness-95",
        tonal:
          "bg-accent-soft text-accent-ink border border-accent/20 hover:bg-accent/18",
        outline:
          "bg-surface text-ink border border-line-strong hover:bg-subtle",
        ghost:
          "bg-transparent text-ink-muted hover:text-ink hover:bg-subtle",
        danger:
          "bg-danger text-white shadow-xs hover:brightness-108",
        dangerGhost:
          "bg-danger-soft text-danger border border-danger/20 hover:bg-danger/20",
      },
      size: {
        xs: "h-7 px-2.5 text-xs rounded-md",
        sm: "h-8 px-3 text-[12.5px]",
        md: "h-9 px-3.5 text-[13px]",
        lg: "h-10 px-4 text-sm",
        icon: "size-8 p-0",
        iconSm: "size-7 p-0 rounded-md",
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
