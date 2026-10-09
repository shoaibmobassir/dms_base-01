import { createContext, useContext } from "react";

/** Inside a workbench tab: open the Word editor for a document in place of its reading tab (UX audit WB-4). */
export const WorkbenchEditContext = createContext<((documentId: string, title: string) => void) | null>(null);
export const useWorkbenchEdit = () => useContext(WorkbenchEditContext);
