"""
PDF Extractor Module

Discovers and extracts text content from PDF files for species data.
Searches for PDFs by species name and aggregates content for LLM processing.
"""

import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pdfplumber

logger = logging.getLogger(__name__)

# pdfplumber uses pdfminer.six under the hood. When the root logger is set to DEBUG
# (e.g. via --verbose), pdfminer emits extremely verbose token-level logs that
# drown out our progress output. Keep them quiet.
logging.getLogger("pdfminer").setLevel(logging.WARNING)
logging.getLogger("pdfplumber").setLevel(logging.WARNING)


@dataclass
class PDFContent:
    """Represents extracted content from a PDF file."""
    filepath: str
    filename: str
    text: str
    page_count: int
    pages: Dict[int, str] = field(default_factory=dict)
    error: Optional[str] = None


@dataclass
class SpeciesEvidence:
    """Aggregated evidence bundle for a species from multiple PDFs."""
    species_name: str
    pdf_contents: List[PDFContent]
    combined_text: str
    total_pages: int
    source_files: List[str]


def discover_pdfs_for_species(
    base_directory: str,
    species_name: str,
    case_insensitive: bool = True
) -> List[str]:
    """
    Recursively search for PDFs containing the species name.
    
    Args:
        base_directory: Root directory to search from.
        species_name: The species name to search for in PDF filenames.
        case_insensitive: Whether to perform case-insensitive matching.
        
    Returns:
        List of absolute paths to matching PDF files.
    """
    matching_pdfs: List[str] = []
    base_path = Path(base_directory)

    start = time.perf_counter()
    
    if not base_path.exists():
        logger.error(f"Base directory does not exist: {base_directory}")
        return matching_pdfs
    
    strict_terms, genus_terms, epithet_terms = _get_search_terms(species_name)

    def _match_paths(terms: List[str]) -> List[str]:
        matches: List[str] = []
        for pdf_path in base_path.rglob("*.pdf"):
            filename = pdf_path.name
            check_name = filename.lower() if case_insensitive else filename

            for term in terms:
                check_term = term.lower() if case_insensitive else term
                if check_term and check_term in check_name:
                    matches.append(str(pdf_path.absolute()))
                    logger.debug(f"Found matching PDF: {pdf_path}")
                    break
        return matches

    logger.debug(f"Searching for PDFs (strict/binomial) with terms: {strict_terms}")
    matching_pdfs = _match_paths(strict_terms)

    if not matching_pdfs and genus_terms:
        logger.debug(
            f"No strict PDF matches for '{species_name}'. Falling back to genus terms: {genus_terms}"
        )
        matching_pdfs = _match_paths(genus_terms)

    if not matching_pdfs and epithet_terms:
        logger.debug(
            f"No binomial/genus PDF matches for '{species_name}'. Falling back to epithet terms: {epithet_terms}"
        )
        matching_pdfs = _match_paths(epithet_terms)
    
    logger.info(f"Found {len(matching_pdfs)} PDFs for species '{species_name}'")
    logger.info(
        f"PDF discovery took {time.perf_counter() - start:.2f}s for '{species_name}'"
    )
    return matching_pdfs


def _get_search_terms(species_name: str) -> Tuple[List[str], List[str], List[str]]:
    """
    Generate search terms from a species name.
    
    Args:
        species_name: The full scientific species name.
        
    Returns:
        List of search terms to match against filenames.
    """
    strict_terms: List[str] = []
    genus_terms: List[str] = []
    epithet_terms: List[str] = []

    # Use the base scientific name before any parenthetical notes/synonyms.
    # Example: "Gentiana clausa(syn. g. andrewsii)" -> "Gentiana clausa"
    base_name = species_name.split("(", 1)[0].strip()

    def _canonical_tokens(name: str) -> List[str]:
        # Keep simple whitespace tokenization, but strip common punctuation.
        # This helps with authorities like "L" / "L." and minor formatting.
        raw = [t.strip().strip(",;:") for t in name.split() if t.strip()]
        return raw

    parts = _canonical_tokens(base_name) if base_name else _canonical_tokens(species_name)
    genus = parts[0] if len(parts) >= 1 else ""
    epithet = parts[1] if len(parts) >= 2 else ""

    # Strict matches (preferred): genus + epithet together.
    # This avoids pulling unrelated PDFs that share a common epithet.
    if genus and epithet:
        binomial = f"{genus} {epithet}"
        strict_terms.extend([
            binomial,
            binomial.replace(" ", "_"),
            binomial.replace(" ", "-"),
        ])

    # Also include the base name as-entered (may include authors like "L").
    # This can help when filenames include authorities.
    if base_name:
        strict_terms.extend([
            base_name,
            base_name.replace(" ", "_"),
            base_name.replace(" ", "-"),
        ])

    # Genus fallback: sometimes PDFs are filed at genus level.
    if genus and len(genus) >= 3:
        genus_terms.extend([genus, genus.replace(" ", "_")])

    # Epithet fallback (last resort): can be noisy (e.g., "racemosa").
    if epithet and len(epithet) > 4:
        epithet_terms.append(epithet)

    # De-duplicate while preserving order.
    def _dedupe(items: List[str]) -> List[str]:
        seen = set()
        out: List[str] = []
        for item in items:
            if not item:
                continue
            key = item.lower()
            if key in seen:
                continue
            seen.add(key)
            out.append(item)
        return out

    return _dedupe(strict_terms), _dedupe(genus_terms), _dedupe(epithet_terms)


def extract_pdf_content(pdf_path: str) -> PDFContent:
    """
    Extract text content from a PDF file.
    
    Args:
        pdf_path: Path to the PDF file.
        
    Returns:
        PDFContent object with extracted text and metadata.
    """
    filepath = Path(pdf_path)

    start = time.perf_counter()
    
    if not filepath.exists():
        return PDFContent(
            filepath=pdf_path,
            filename=filepath.name,
            text="",
            page_count=0,
            error=f"File not found: {pdf_path}"
        )
    
    try:
        pages_text: Dict[int, str] = {}
        full_text_parts: List[str] = []
        
        with pdfplumber.open(pdf_path) as pdf:
            page_count = len(pdf.pages)
            
            for page_num, page in enumerate(pdf.pages, start=1):
                try:
                    page_text = page.extract_text() or ""
                    pages_text[page_num] = page_text
                    
                    if page_text:
                        full_text_parts.append(f"\n--- Page {page_num} ---\n{page_text}")
                        
                except Exception as e:
                    logger.warning(f"Error extracting page {page_num} from {pdf_path}: {e}")
                    pages_text[page_num] = f"[Error extracting page: {e}]"
        
        full_text = "\n".join(full_text_parts)
        
        logger.debug(f"Extracted {len(full_text)} characters from {filepath.name}")

        logger.info(
            f"PDF extract took {time.perf_counter() - start:.2f}s: {filepath.name} "
            f"({page_count} pages, {len(full_text)} chars)"
        )
        
        return PDFContent(
            filepath=pdf_path,
            filename=filepath.name,
            text=full_text,
            page_count=page_count,
            pages=pages_text
        )
        
    except Exception as e:
        logger.error(f"Error reading PDF {pdf_path}: {e}")
        logger.info(
            f"PDF extract failed after {time.perf_counter() - start:.2f}s: {filepath.name}"
        )
        return PDFContent(
            filepath=pdf_path,
            filename=filepath.name,
            text="",
            page_count=0,
            error=str(e)
        )


def extract_evidence_for_species(
    base_directory: str,
    species_name: str
) -> SpeciesEvidence:
    """
    Discover and extract all PDF evidence for a given species.
    
    Args:
        base_directory: Root directory to search for PDFs.
        species_name: The species name to collect evidence for.
        
    Returns:
        SpeciesEvidence object containing all extracted content.
    """
    # Discover relevant PDFs
    pdf_paths = discover_pdfs_for_species(base_directory, species_name)

    def _priority_rank(filename: str) -> int:
        name = filename.lower()
        if "mbg" in name:
            return 0
        if "usda" in name or "plantguide" in name:
            return 1
        if "inat" in name or "inaturalist" in name:
            return 2
        if "lbj" in name:
            return 3
        if "ncsu" in name:
            return 4
        if "wikipedia" in name:
            return 5
        return 6

    # Ensure a deterministic ordering and present higher-trust sources first.
    pdf_paths = sorted(pdf_paths, key=lambda p: (_priority_rank(Path(p).name), Path(p).name.lower()))
    
    if not pdf_paths:
        logger.warning(f"No PDFs found for species: {species_name}")
        return SpeciesEvidence(
            species_name=species_name,
            pdf_contents=[],
            combined_text="",
            total_pages=0,
            source_files=[]
        )
    
    # Extract content from each PDF
    pdf_contents: List[PDFContent] = []
    combined_parts: List[str] = []
    total_pages = 0
    source_files: List[str] = []
    
    for pdf_path in pdf_paths:
        content = extract_pdf_content(pdf_path)
        pdf_contents.append(content)
        
        if content.text and not content.error:
            header = f"\n{'='*60}\nSOURCE: {content.filename}\n{'='*60}\n"
            combined_parts.append(header + content.text)
            total_pages += content.page_count
            source_files.append(content.filename)
        elif content.error:
            logger.warning(f"Error with PDF {content.filename}: {content.error}")
    
    combined_text = "\n".join(combined_parts)
    
    logger.info(
        f"Extracted evidence for '{species_name}': "
        f"{len(source_files)} PDFs, {total_pages} pages, {len(combined_text)} chars"
    )
    
    return SpeciesEvidence(
        species_name=species_name,
        pdf_contents=pdf_contents,
        combined_text=combined_text,
        total_pages=total_pages,
        source_files=source_files
    )


def summarize_evidence(evidence: SpeciesEvidence) -> str:
    """
    Create a human-readable summary of collected evidence.
    
    Args:
        evidence: The SpeciesEvidence object to summarize.
        
    Returns:
        A formatted summary string.
    """
    lines = [
        f"Evidence Summary for: {evidence.species_name}",
        f"{'='*50}",
        f"Total source files: {len(evidence.source_files)}",
        f"Total pages: {evidence.total_pages}",
        f"Total characters: {len(evidence.combined_text)}",
        "",
        "Source files:"
    ]
    
    for content in evidence.pdf_contents:
        status = "✓" if not content.error else f"✗ ({content.error})"
        lines.append(f"  {status} {content.filename} ({content.page_count} pages)")
    
    return "\n".join(lines)


if __name__ == "__main__":
    import sys
    
    logging.basicConfig(level=logging.INFO)
    
    # Use command line arguments or defaults
    if len(sys.argv) > 2:
        base_dir = sys.argv[1]
        test_species = sys.argv[2]
    else:
        project_root = Path(__file__).resolve().parent.parent
        base_dir = str(project_root / "data" / "pdfs")
        test_species = "Aquilegia canadensis"
        print(f"Usage: python pdf_extractor.py <pdf_directory> <species_name>")
        print(f"Using defaults: {base_dir}, {test_species}\n")
    
    evidence = extract_evidence_for_species(base_dir, test_species)
    print(summarize_evidence(evidence))
    
    if evidence.combined_text:
        print(f"\nFirst 500 characters of combined text:")
        print(evidence.combined_text[:500])
