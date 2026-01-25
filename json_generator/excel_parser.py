"""
Excel Parser Module

Extracts and normalizes species names from Excel files with multiple sheets.
Uses built-in XML parsing to avoid external dependencies.
"""

import logging
import zipfile
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from xml.etree import ElementTree as ET

logger = logging.getLogger(__name__)


_NS = {
    "ss": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
}


def _xlsx_read_text(zf: zipfile.ZipFile, path: str) -> Optional[str]:
    try:
        with zf.open(path) as f:
            return f.read().decode("utf-8", errors="replace")
    except KeyError:
        return None


def _xlsx_load_shared_strings(zf: zipfile.ZipFile) -> List[str]:
    xml = _xlsx_read_text(zf, "xl/sharedStrings.xml")
    if not xml:
        return []
    root = ET.fromstring(xml)
    strings: List[str] = []
    for si in root.findall("ss:si", _NS):
        # A shared string can be a plain <t> or rich text with multiple <r><t>
        parts: List[str] = []
        t = si.find("ss:t", _NS)
        if t is not None and t.text is not None:
            parts.append(t.text)
        else:
            for r in si.findall("ss:r", _NS):
                rt = r.find("ss:t", _NS)
                if rt is not None and rt.text is not None:
                    parts.append(rt.text)
        strings.append("".join(parts))
    return strings


def _xlsx_list_sheets(zf: zipfile.ZipFile) -> List[Tuple[str, str]]:
    """Return list of (sheet_name, sheet_xml_path)"""
    workbook_xml = _xlsx_read_text(zf, "xl/workbook.xml")
    rels_xml = _xlsx_read_text(zf, "xl/_rels/workbook.xml.rels")
    if not workbook_xml or not rels_xml:
        raise ValueError("Invalid .xlsx: missing workbook.xml or workbook relationships")

    wb_root = ET.fromstring(workbook_xml)
    rels_root = ET.fromstring(rels_xml)

    rels_map: Dict[str, str] = {}
    for rel in rels_root.findall("rel:Relationship", _NS):
        rid = rel.attrib.get("Id")
        target = rel.attrib.get("Target")
        if rid and target:
            # Targets are relative to xl/
            rels_map[rid] = f"xl/{target.lstrip('/')}"

    sheets: List[Tuple[str, str]] = []
    sheets_node = wb_root.find("ss:sheets", _NS)
    if sheets_node is None:
        return sheets
    for sheet in sheets_node.findall("ss:sheet", _NS):
        name = sheet.attrib.get("name")
        rid = sheet.attrib.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
        if not name or not rid:
            continue
        target = rels_map.get(rid)
        if not target:
            continue
        sheets.append((name, target))
    return sheets


def _xlsx_cell_value(cell: ET.Element, shared_strings: List[str]) -> str:
    t = cell.attrib.get("t")
    if t == "s":
        v = cell.find("ss:v", _NS)
        if v is None or v.text is None:
            return ""
        try:
            idx = int(v.text)
            return shared_strings[idx] if 0 <= idx < len(shared_strings) else ""
        except Exception:
            return ""
    if t == "inlineStr":
        is_node = cell.find("ss:is", _NS)
        if is_node is None:
            return ""
        t_node = is_node.find("ss:t", _NS)
        return (t_node.text or "") if t_node is not None else ""
    # default: number or plain string in <v>
    v = cell.find("ss:v", _NS)
    return (v.text or "") if v is not None else ""


def _xlsx_row_values(row: ET.Element, shared_strings: List[str]) -> List[str]:
    # Cells are sparse; use the cell reference (e.g. A1) to place values.
    cells = row.findall("ss:c", _NS)
    values_by_col: Dict[int, str] = {}
    max_col = 0
    for c in cells:
        ref = c.attrib.get("r", "")
        # Extract column letters from ref
        col_letters = "".join(ch for ch in ref if ch.isalpha())
        if not col_letters:
            continue
        col_num = 0
        for ch in col_letters.upper():
            col_num = col_num * 26 + (ord(ch) - ord("A") + 1)
        max_col = max(max_col, col_num)
        values_by_col[col_num] = _xlsx_cell_value(c, shared_strings)

    if max_col == 0:
        return []
    return [values_by_col.get(i, "") for i in range(1, max_col + 1)]


def extract_species_from_excel(excel_path: str, column_name: str = "Scientific Name") -> List[str]:
    """
    Extract unique species names from all sheets in an Excel file.
    
    Args:
        excel_path: Path to the Excel file containing species data.
        column_name: The column name to extract species names from.
        
    Returns:
        List of unique, normalized species names.
        
    Raises:
        FileNotFoundError: If the Excel file does not exist.
        ValueError: If no species names could be extracted.
    """
    path = Path(excel_path)
    if not path.exists():
        raise FileNotFoundError(f"Excel file not found: {excel_path}")

    # The '~$' workbook is typically a temporary lock file created by Excel.
    # It is often unreadable and can cause pandas/openpyxl to hang.
    # We keep the CLI default per spec, but fall back automatically here.
    if path.name.startswith("~$"):
        fallback = path.with_name(path.name.replace("~$", "", 1))
        if fallback.exists():
            logger.warning(
                f"Excel path '{path.name}' looks like an Office lock file; "
                f"falling back to '{fallback.name}'."
            )
            path = fallback
            excel_path = str(fallback)
    
    logger.info(f"Reading Excel file: {excel_path}")

    species_set: Set[str] = set()

    try:
        with zipfile.ZipFile(excel_path, "r") as zf:
            shared_strings = _xlsx_load_shared_strings(zf)
            sheets = _xlsx_list_sheets(zf)
            logger.info(f"Found {len(sheets)} sheets: {[name for name, _ in sheets]}")

            target_header = (column_name or "").strip().lower()

            for sheet_name, sheet_path in sheets:
                sheet_xml = _xlsx_read_text(zf, sheet_path)
                if not sheet_xml:
                    logger.warning(f"Skipping sheet '{sheet_name}': missing xml {sheet_path}")
                    continue

                root = ET.fromstring(sheet_xml)
                sheet_data = root.find("ss:sheetData", _NS)
                if sheet_data is None:
                    logger.debug(f"Skipping sheet '{sheet_name}': no sheetData")
                    continue

                # Find header row in first 10 rows that contains the target header
                header_values: Optional[List[str]] = None
                header_row_index = None
                for i, row in enumerate(sheet_data.findall("ss:row", _NS)[:10], start=1):
                    values = [v.strip() for v in _xlsx_row_values(row, shared_strings)]
                    if not values or not any(values):
                        continue
                    header_values = values
                    header_row_index = i
                    break

                if not header_values or header_row_index is None:
                    logger.debug(f"Skipping sheet '{sheet_name}': empty")
                    continue

                header_lc = [h.lower() for h in header_values]
                if target_header not in header_lc:
                    logger.debug(f"Skipping sheet '{sheet_name}': no '{column_name}' column")
                    continue

                col_idx = header_lc.index(target_header)  # 0-based
                extracted_count = 0

                # Iterate remaining rows after header_row_index
                rows = sheet_data.findall("ss:row", _NS)
                for row in rows[header_row_index:]:
                    values = _xlsx_row_values(row, shared_strings)
                    if col_idx >= len(values):
                        continue
                    value = values[col_idx]
                    if not value or not str(value).strip():
                        continue
                    normalized = normalize_species_name(str(value))
                    if normalized:
                        species_set.add(normalized)
                        extracted_count += 1

                logger.info(f"Extracted {extracted_count} species from sheet '{sheet_name}'")

    except Exception as e:
        logger.error(f"Error reading Excel file via .xlsx XML parsing: {e}")
        raise
    
    species_list = sorted(list(species_set))
    
    if not species_list:
        raise ValueError(f"No species names extracted from {excel_path}")
    
    logger.info(f"Total unique species extracted: {len(species_list)}")
    return species_list


def normalize_species_name(name: str) -> str:
    """
    Normalize a species name by trimming whitespace and standardizing case.
    
    Args:
        name: Raw species name string.
        
    Returns:
        Normalized species name or empty string if invalid.
    """
    if not name or not isinstance(name, str):
        return ""
    
    # Strip whitespace
    name = name.strip()
    
    # Skip if empty or just whitespace
    if not name:
        return ""
    
    # Skip invalid entries (numbers only, special characters only, etc.)
    if name.replace(" ", "").isdigit():
        return ""
    
    # Normalize case: Capitalize first letter of genus, lowercase species epithet
    parts = name.split()
    if len(parts) >= 2:
        # Binomial nomenclature: Genus species
        normalized_parts = [parts[0].capitalize()] + [p.lower() for p in parts[1:]]
        return " ".join(normalized_parts)
    elif len(parts) == 1:
        # Single word - just capitalize
        return parts[0].capitalize()
    
    return name


def get_species_filename(species_name: str) -> str:
    """
    Convert a species name to a valid filename.
    
    Args:
        species_name: The scientific species name.
        
    Returns:
        A filename-safe version of the species name.
    """
    # Replace spaces with underscores
    filename = species_name.replace(" ", "_")
    
    # Remove any characters that might be problematic in filenames
    invalid_chars = '<>:"/\\|?*'
    for char in invalid_chars:
        filename = filename.replace(char, "")
    
    return filename


if __name__ == "__main__":
    import sys
    
    logging.basicConfig(level=logging.INFO)
    
    # Use command line argument or default to project's Excel file
    if len(sys.argv) > 1:
        test_path = sys.argv[1]
    else:
        project_root = Path(__file__).resolve().parent.parent
        test_path = str(project_root / "Species initial list.xlsx")
    
    try:
        species = extract_species_from_excel(test_path)
        print(f"\nExtracted {len(species)} species:")
        for sp in species[:10]:
            print(f"  - {sp}")
        if len(species) > 10:
            print(f"  ... and {len(species) - 10} more")
    except Exception as e:
        print(f"Error: {e}")
