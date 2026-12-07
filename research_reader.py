#!/usr/bin/env python3
"""Local reader for Rachel Villari dissertation corpus and Hilma notes.

Built for Claude/tool use: returns small, citation-ready text blocks from local
data. No network. No data is bundled by default.

Expected local inputs (configurable):
- Dissertation corpus dir: pages.jsonl / chunks.jsonl / figures.jsonl / dissertation.md
- Notes SQLite DB: notes-assistant/data/notes.sqlite3 (table: pages)

Commands print JSON to stdout so an agent can consume them.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Iterable

DEFAULT_DISSERTATION = Path("knowledge/dissertation")
DEFAULT_NOTES_DB = Path("notes-assistant/data/notes.sqlite3")


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    items = []
    if not path.exists():
        return items
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue
            if isinstance(obj, dict):
                items.append(obj)
    return items


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def _score(text: str, query: str) -> int:
    t = text.lower()
    score = 0
    for term in [x for x in re.findall(r"\w+", query.lower()) if len(x) > 1]:
        score += t.count(term)
    return score


class DissertationReader:
    def __init__(self, root: str | Path = DEFAULT_DISSERTATION):
        self.root = Path(root)
        self.pages = _load_jsonl(self.root / "pages.jsonl")
        self.chunks = _load_jsonl(self.root / "chunks.jsonl")
        self.figures = _load_jsonl(self.root / "figures.jsonl")
        # build page index
        self.page_by_no: dict[int, dict[str, Any]] = {}
        for p in self.pages:
            no = p.get("page_no") or p.get("page") or p.get("page_number")
            if isinstance(no, int):
                self.page_by_no[no] = p

    def info(self) -> dict[str, Any]:
        return {
            "root": str(self.root),
            "exists": self.root.exists(),
            "pages": len(self.pages),
            "chunks": len(self.chunks),
            "figures": len(self.figures),
            "has_dissertation_md": (self.root / "dissertation.md").exists(),
        }

    def page(self, page_no: int) -> dict[str, Any]:
        p = self.page_by_no.get(page_no)
        if not p:
            return {"error": "page not found", "page_no": page_no}
        text = p.get("text") or p.get("content") or ""
        return {
            "page_no": page_no,
            "citation": f"Rachel Villari dissertation p.{page_no}",
            "text": text,
            "source_path": str(self.root / "pages.jsonl"),
            "meta": {k: v for k, v in p.items() if k not in {"text", "content"}},
        }

    def search(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        hits = []
        for c in self.chunks or self.pages:
            text = str(c.get("text") or c.get("content") or "")
            if not text.strip():
                continue
            s = _score(text, query)
            if s <= 0:
                continue
            page_no = c.get("page_no") or c.get("page") or c.get("page_number") or c.get("start_page")
            snippet = _norm(text)
            qterms = [x for x in re.findall(r"\w+", query.lower()) if len(x) > 1]
            pos = min((snippet.lower().find(t) for t in qterms if snippet.lower().find(t) >= 0), default=0)
            start = max(0, pos - 160)
            end = min(len(snippet), pos + 360)
            hits.append({
                "score": s,
                "page_no": page_no,
                "citation": f"Rachel Villari dissertation p.{page_no}" if page_no else "Rachel Villari dissertation",
                "snippet": snippet[start:end],
                "chunk_id": c.get("chunk_id") or c.get("id"),
            })
        hits.sort(key=lambda x: (-x["score"], x.get("page_no") or 10**9))
        return hits[:max(0, limit)]

    def context(self, query: str, limit: int = 3, max_chars: int = 3500) -> str:
        hits = self.search(query, limit=limit)
        parts = []
        total = 0
        for h in hits:
            page = h.get("page_no")
            block = f"[{h['citation']}]\n"
            if isinstance(page, int):
                page_obj = self.page(page)
                text = _norm(str(page_obj.get("text") or ""))
            else:
                text = h.get("snippet", "")
            text = text[:1200]
            block += text + "\n"
            if total + len(block) > max_chars:
                break
            parts.append(block)
            total += len(block)
        return "\n---\n".join(parts).strip()


class NotesReader:
    def __init__(self, db_path: str | Path = DEFAULT_NOTES_DB):
        self.db_path = Path(db_path)

    def _connect(self) -> sqlite3.Connection:
        if not self.db_path.exists():
            raise FileNotFoundError(f"notes db not found: {self.db_path}")
        con = sqlite3.connect(str(self.db_path))
        con.row_factory = sqlite3.Row
        return con

    def info(self) -> dict[str, Any]:
        if not self.db_path.exists():
            return {"db": str(self.db_path), "exists": False}
        con = self._connect()
        try:
            tables = [r[0] for r in con.execute("select name from sqlite_master where type='table'").fetchall()]
            pages = con.execute("select count(*) from pages").fetchone()[0] if "pages" in tables else None
            return {"db": str(self.db_path), "exists": True, "tables": tables, "pages": pages}
        finally:
            con.close()

    def search(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        con = self._connect()
        try:
            rows = []
            # detect column names
            cols = [r[1] for r in con.execute("pragma table_info(pages)").fetchall()]
            file_col = "pdf_file" if "pdf_file" in cols else "file"
            page_col = "pdf_page" if "pdf_page" in cols else "page"
            try:
                rows = con.execute(
                    f"""
                    select p.{file_col} as file, p.{page_col} as page, p.text, snippet(pages_fts, 2, '[', ']', ' ... ', 18) as sn
                    from pages_fts
                    join pages p on p.id = pages_fts.rowid
                    where pages_fts match ?
                    limit ?
                    """,
                    (query, limit),
                ).fetchall()
            except Exception:
                rows = con.execute(
                    f"select {file_col} as file, {page_col} as page, text from pages where text like ? limit ?",
                    (f"%{query}%", limit),
                ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                text = _norm(str(d.get("text") or ""))
                out.append({
                    "file": d.get("file"),
                    "page": d.get("page"),
                    "citation": f"{d.get('file')}:{d.get('page')}",
                    "snippet": d.get("sn") or text[:320],
                })
            return out
        finally:
            con.close()

    def page(self, pdf_file: str, pdf_page: int) -> dict[str, Any]:
        con = self._connect()
        try:
            cols = [r[1] for r in con.execute("pragma table_info(pages)").fetchall()]
            file_col = "pdf_file" if "pdf_file" in cols else "file"
            page_col = "pdf_page" if "pdf_page" in cols else "page"
            row = con.execute(
                f"select {file_col} as file, {page_col} as page, text from pages where {file_col}=? and {page_col}=? limit 1",
                (pdf_file, pdf_page),
            ).fetchone()
            if not row:
                return {"error": "page not found", "file": pdf_file, "page": pdf_page}
            d = dict(row)
            d["citation"] = f"{d['file']}:{d['page']}"
            return d
        finally:
            con.close()

    def context(self, query: str, limit: int = 3, max_chars: int = 3500) -> str:
        hits = self.search(query, limit=limit)
        parts = []
        total = 0
        for h in hits:
            page = self.page(h["file"], int(h["page"]))
            text = _norm(str(page.get("text") or h.get("snippet") or ""))[:1200]
            block = f"[{h['citation']}]\n{text}\n"
            if total + len(block) > max_chars:
                break
            parts.append(block)
            total += len(block)
        return "\n---\n".join(parts).strip()


def _out(obj: Any) -> None:
    import sys
    text = json.dumps(obj, ensure_ascii=False) if not isinstance(obj, str) else obj
    sys.stdout.buffer.write((text + "\n").encode("utf-8"))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Local reader for dissertation + notes (Claude-friendly JSON output).")
    p.add_argument("--dissertation", default=str(DEFAULT_DISSERTATION))
    p.add_argument("--notes-db", default=str(DEFAULT_NOTES_DB))
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("info")
    s.set_defaults(func=lambda a: _out({
        "dissertation": DissertationReader(a.dissertation).info(),
        "notes": NotesReader(a.notes_db).info(),
    }))

    s = sub.add_parser("dissertation-search")
    s.add_argument("query")
    s.add_argument("--limit", type=int, default=5)
    s.set_defaults(func=lambda a: _out(DissertationReader(a.dissertation).search(a.query, a.limit)))

    s = sub.add_parser("dissertation-page")
    s.add_argument("page_no", type=int)
    s.set_defaults(func=lambda a: _out(DissertationReader(a.dissertation).page(a.page_no)))

    s = sub.add_parser("dissertation-context")
    s.add_argument("query")
    s.add_argument("--limit", type=int, default=3)
    s.set_defaults(func=lambda a: _out(DissertationReader(a.dissertation).context(a.query, a.limit)))

    s = sub.add_parser("notes-search")
    s.add_argument("query")
    s.add_argument("--limit", type=int, default=5)
    s.set_defaults(func=lambda a: _out(NotesReader(a.notes_db).search(a.query, a.limit)))

    s = sub.add_parser("notes-page")
    s.add_argument("pdf_file")
    s.add_argument("pdf_page", type=int)
    s.set_defaults(func=lambda a: _out(NotesReader(a.notes_db).page(a.pdf_file, a.pdf_page)))

    s = sub.add_parser("notes-context")
    s.add_argument("query")
    s.add_argument("--limit", type=int, default=3)
    s.set_defaults(func=lambda a: _out(NotesReader(a.notes_db).context(a.query, a.limit)))

    args = p.parse_args(argv)
    args.func(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
