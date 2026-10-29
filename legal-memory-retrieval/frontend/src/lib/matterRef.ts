/** The firm file number (00001-0001). The external reference stays on the matter's own page. */
export function firmNumber(
  row: { matter_number?: string | null; matter_code?: string | null } | null | undefined,
): string {
  const number = row?.matter_number?.trim();
  if (number) return number;
  return (row?.matter_code || "").trim();
}
