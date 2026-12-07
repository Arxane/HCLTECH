"""Text extraction (pypdf for PDF, plain read for Markdown) and chunking."""
import re
from pathlib import Path

from pypdf import PdfReader

ALLOWED_SUFFIXES = {".pdf", ".md", ".markdown"}


def extract_text(path: Path) -> str:
    if path.suffix.lower() == ".pdf":
        return "\n\n".join(page.extract_text() or "" for page in PdfReader(str(path)).pages)
    return path.read_text(encoding="utf-8", errors="ignore")


def chunk_text(text: str, max_chars: int = 800, overlap: int = 150) -> list[str]:
    """Pack paragraphs into ~max_chars chunks; long paragraphs are split with overlap."""
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks, current = [], ""
    for p in paragraphs:
        while len(p) > max_chars:                      # very long paragraph
            if current:
                chunks.append(current)
                current = ""
            chunks.append(p[:max_chars])
            p = p[max_chars - overlap:]
        if len(current) + len(p) + 2 > max_chars and current:
            chunks.append(current)
            current = current[-overlap:] + "\n\n" + p if overlap else p
        else:
            current = f"{current}\n\n{p}" if current else p
    if current:
        chunks.append(current)
    return chunks
