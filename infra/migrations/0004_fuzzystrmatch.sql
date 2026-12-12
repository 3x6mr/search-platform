-- Edit distance for typo correction: a suggested word must be within a few edits of
-- what was typed, so nonsense input is not "corrected" into unrelated words.
create extension if not exists fuzzystrmatch with schema extensions;
