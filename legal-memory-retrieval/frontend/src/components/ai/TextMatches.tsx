import { Link } from "react-router-dom";
import { useDocumentPanel } from "@/components/ai/DocumentPanelDrawer";
import { Icon } from "@/components/common/primitives";
import type { TextMatches as Matches } from "@/api/types";

/** A snippet with the matched words (between << and >>) marked. */
function Snippet({ text }: { text: string }) {
  // The stored text is markdown from the file's headings and bold runs: shown here as plain words.
  const parts = text.replace(/\*\*|__|#+ /g, "").replace(/\s+/g, " ").split(/<<(.*?)>>/g);
  return (
    <p dir="auto" className="mt-0.5 line-clamp-2 text-xs text-muted-foreground">
      {parts.map((part, i) => (i % 2 ? <mark key={i} className="rounded-[2px] bg-wine-soft text-wine">{part}</mark> : part))}
    </p>
  );
}

/**
 * Documents that contain the words asked about. They are matches, not support for an answer, and say so: nothing
 * here carries a citation number.
 */
export function TextMatches({ found }: { found: Matches }) {
  const panel = useDocumentPanel();
  const { documents, total, as_written } = found;
  return (
    <div data-testid="ask-text-matches">
      <h3 className="text-sm font-semibold text-foreground">
        {as_written ? "Documents with these words" : "Documents with all of these words"}
        <span className="ml-1 font-normal text-muted-foreground">
          {total > documents.length ? `${documents.length} of ${total.toLocaleString()}` : total}
        </span>
      </h3>
      <ul className="mt-2 divide-y divide-border/70">
        {documents.map((d) => (
          <li key={d.document_id} className="flex items-start gap-3 py-2.5" data-testid="ask-text-match">
            <Icon name="description" className="mt-0.5 text-muted-foreground" style={{ fontSize: 18 }} aria-hidden />
            <div className="min-w-0 flex-1">
              <button
                type="button"
                dir="auto"
                onClick={() => panel?.openDocument(d.document_id, { title: d.title ?? undefined, label: "Contains these words" })}
                className="block w-full truncate text-start text-sm font-medium text-foreground hover:text-wine"
                title={d.title ?? d.document_id}
              >
                {d.title ?? d.document_id}
              </button>
              <p className="truncate text-xs text-muted-foreground">
                <Link to={`/matters/${d.matter_id}`} className="font-medium text-foreground/80 hover:text-wine">
                  {d.matter_label}
                </Link>
                {[d.matter_title, d.page_number != null ? `p. ${d.page_number}` : null,
                  found.as_written && d.as_written ? "as written" : null]
                  .filter(Boolean)
                  .map((x) => ` · ${x}`)
                  .join("")}
              </p>
              {d.snippet && <Snippet text={d.snippet} />}
            </div>
            <Link
              to={`/documents/${encodeURIComponent(d.document_id)}`}
              className="rounded p-1 text-muted-foreground hover:bg-secondary hover:text-foreground"
              title="Open the document page"
              aria-label={`Open ${d.title ?? d.document_id}`}
            >
              <Icon name="open_in_new" style={{ fontSize: 16 }} />
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}
