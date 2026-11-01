import type { ComponentProps, ReactNode } from "react";
import type { Level } from "@/api/workspaces";
import { ContainerBrowser } from "@/components/browser/ContainerBrowser";

/**
 * A matter's documents as a lawyer expects to browse them: the folder tree on the left, the open folder's contents
 * on the right with the number people quote, the version, and who has a document checked out. The same browser
 * serves projects, libraries and the firm's templates.
 */
export function MatterDocumentBrowser({ matterId, title, level, onAdd, extra }: {
  matterId: string;
  title: string;
  level?: Level;
  onAdd?: ComponentProps<typeof ContainerBrowser>["onAdd"];
  extra?: ReactNode;
}) {
  return <ContainerBrowser kind="matter" id={matterId} label={title} level={level} onAdd={onAdd} extra={extra} />;
}
