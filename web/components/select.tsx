import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

/** A native select, so it works with keyboards, phones and screen readers as is. */
export function Select({ className, ...props }: ComponentProps<"select">) {
  return (
    <select
      className={cn(
        "h-9 w-full rounded-xl border border-glass-edge bg-glass-inset px-3 text-sm text-foreground focus-visible:outline-2 focus-visible:outline-ring disabled:opacity-50 [&>option]:bg-background",
        className,
      )}
      {...props}
    />
  );
}
