-- The canonical text, stored at insert so the similarity signal compares 25 rows without
-- canonicalising each. NULL for rows written before this column; they are canonicalised on read.
ALTER TABLE patterns ADD COLUMN canonical_text TEXT;
