-- Plan 39: how a firm's PDFs and scans are read. NULL = the deployment's PDF_PARSER; 'nvidia' sends that firm's
-- pages to NVIDIA's parsing model, so it is set per firm (a third party sees the pages), never for all firms.
ALTER TABLE firms ADD COLUMN IF NOT EXISTS pdf_parser TEXT;
ALTER TABLE firms DROP CONSTRAINT IF EXISTS firms_pdf_parser_check;
ALTER TABLE firms ADD CONSTRAINT firms_pdf_parser_check CHECK (pdf_parser IS NULL OR pdf_parser IN ('text', 'nvidia'));
