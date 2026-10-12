import { MonoId } from "@/components/common/primitives";
import { useApp } from "@/context/AppContext";

/** The number lawyers quote for a document ("85423.4"). Click copies it. */
export function DocNumber({ value, className }: { value: string | number; className?: string }) {
  const { toast } = useApp();
  const text = String(value);
  return (
    <button
      type="button"
      className={className}
      title="Copy the document number"
      data-testid="doc-number"
      onClick={(e) => {
        e.stopPropagation();
        void navigator.clipboard?.writeText(text).then(
          () => toast(`Copied ${text}`),
          () => toast("Could not copy the number"),
        );
      }}
    >
      <MonoId className="hover:text-foreground">No. {text}</MonoId>
    </button>
  );
}
