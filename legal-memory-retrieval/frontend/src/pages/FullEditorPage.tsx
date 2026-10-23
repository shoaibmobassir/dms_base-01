import { useNavigate, useParams } from "react-router-dom";
import { useDocument } from "@/api/resources";
import { Icon } from "@/components/common/primitives";
import { FullWordEditor } from "@/components/editor/FullWordEditor";

/** The full Word editor on its own page (plan 22, W2b). Its document is loaded too, so the breadcrumb shows the
 * title (not the id) and there is a way back to where the person came from (UX audit IA-6, WE-5). */
export function FullEditorPage() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const doc = useDocument(id, { lean: true });
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex h-8 shrink-0 items-center border-b border-border bg-paper px-3 text-xs">
        <button
          type="button"
          onClick={() => (window.history.length > 1 ? navigate(-1) : navigate(`/documents/${encodeURIComponent(id)}`))}
          className="flex items-center gap-1 text-muted-foreground hover:text-foreground"
          data-testid="full-editor-back"
        >
          <Icon name="arrow_back" style={{ fontSize: 15 }} /> Back{doc.data?.title ? ` to ${doc.data.title}` : ""}
        </button>
      </div>
      <div className="min-h-0 flex-1">
        <FullWordEditor documentId={id} />
      </div>
    </div>
  );
}
