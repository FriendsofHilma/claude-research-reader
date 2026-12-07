# Claude Research Reader

Small local Python tool that makes it easy for Claude (or any agent) to read and cite:

- a local dissertation corpus (`pages.jsonl` / `chunks.jsonl` / `figures.jsonl`)
- local Hilma notes stored in SQLite (`notes-assistant` style DB)

No network. No data bundled.

## Commands

```bash
# show what local sources are available
python research_reader.py info

# dissertation (Rachel Villari corpus)
python research_reader.py dissertation-search "Hilma af Klint" --limit 5
python research_reader.py dissertation-page 235
python research_reader.py dissertation-context "The Ten Largest" --limit 3

# notes (Hilma notes SQLite)
python research_reader.py --notes-db notes-assistant/data/notes.sqlite3 notes-search "atom" --limit 5
python research_reader.py --notes-db notes-assistant/data/notes.sqlite3 notes-page 1046TANK.pdf 17
python research_reader.py --notes-db notes-assistant/data/notes.sqlite3 notes-context "atom" --limit 3
```

## Output

Commands print JSON (or plain context text for `*-context`) to stdout, UTF-8.

Each hit includes a citation:
- dissertation: `Rachel Villari dissertation p.<page>`
- notes: `<file>:<page>`

## Use with Claude

Give Claude the command output as context, or let a tool wrapper call:

```bash
python research_reader.py dissertation-context "your question" --limit 3
python research_reader.py notes-context "your question" --limit 3
```

This keeps responses grounded in local page references instead of memory.

## Expected local data layout

Dissertation dir (default `knowledge/dissertation/`):
- `pages.jsonl` (objects with `page_no`/`page` and `text`)
- `chunks.jsonl` (optional)
- `figures.jsonl` (optional)

Notes DB (default `notes-assistant/data/notes.sqlite3`):
- `pages` table with `file`, `page`, `text` (or `pdf_file`, `pdf_page`, `text`)
- optional `pages_fts` FTS5 table

## Safety / scope

- Read-only over local files.
- Does not publish or upload the dissertation/notes.
- Search is simple lexical scoring/FTS, not semantic AI.