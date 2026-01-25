"""
JSON Generator Module

Automated species JSON generation using multi-LLM validation:
1. Extract species from Excel
2. Collect PDF evidence
3. Generate JSON with two independent LLMs
4. Validate and merge with a third LLM
5. Output validated JSON files
"""

__all__ = [
    "main",
    "excel_parser",
    "pdf_extractor",
    "llm_clients",
    "validator",
    "json_writer",
]
