# Automated Species JSON Generation System

A **research-grade automated data generation pipeline** for biodiversity species data using **multiple LLMs with cross-verification and arbitration**.

## Overview

This system:
1. Extracts species names from Excel spreadsheets
2. Collects and reads all relevant reference PDFs
3. Uses **two independent LLMs** to generate structured JSON
4. Uses a **third LLM as validator + final authority**
5. Outputs **one validated JSON per species** following a fixed template

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                     Species JSON Generation                       │
├─────────────────────────────────────────────────────────────────┤
│                                                                   │
│  ┌──────────┐    ┌───────────────┐    ┌──────────────────────┐  │
│  │  Excel   │───▶│ PDF Discovery │───▶│  Evidence Extraction │  │
│  │  Parser  │    │  & Matching   │    │    (pdfplumber)      │  │
│  └──────────┘    └───────────────┘    └──────────────────────┘  │
│                                                   │               │
│                                                   ▼               │
│  ┌────────────────────────────────────────────────────────────┐  │
│  │              PARALLEL JSON GENERATION                        │  │
│  │  ┌─────────────────┐         ┌─────────────────────────┐   │  │
│  │  │   LLM 1 (GPT)   │         │ LLM 2 (Claude Sonnet)   │   │  │
│  │  │   json_a        │         │      json_b             │   │  │
│  │  └────────┬────────┘         └───────────┬─────────────┘   │  │
│  │           │                               │                  │  │
│  │           └───────────┬───────────────────┘                  │  │
│  │                       ▼                                      │  │
│  │            ┌──────────────────────┐                         │  │
│  │            │  LLM 3 (Claude Opus) │                         │  │
│  │            │  VALIDATOR / ARBITER │                         │  │
│  │            └──────────┬───────────┘                         │  │
│  └───────────────────────┼──────────────────────────────────────┘  │
│                          ▼                                        │
│            ┌──────────────────────────┐                          │
│            │   Final Validated JSON   │                          │
│            │   + Validation Report    │                          │
│            └──────────────────────────┘                          │
│                                                                   │
└─────────────────────────────────────────────────────────────────┘
```

## File Structure

```
JSON/
├── main.py              # Main orchestrator
├── excel_parser.py      # Excel species extraction
├── pdf_extractor.py     # PDF discovery and extraction
├── llm_clients.py       # OpenAI and Anthropic API clients
├── validator.py         # Multi-LLM validation logic
├── json_writer.py       # JSON output handling
├── requirements.txt     # Python dependencies
├── .env                 # API keys (create locally from .env.example; do not commit)
├── .env.example         # Environment template
├── template.json        # JSON template for species
├── logs/                # Processing logs
└── JSON_allspecies/     # Output JSON files
```

## Setup

### 1. Install Dependencies

```bash
cd Pollinator_Yard
pip install -r requirements.txt
```

### 2. Configure API Keys

Create a `.env` file from the template:

```bash
cp .env.example .env
```

Edit `.env` and add your API keys:
```
OPENAI_API_KEY=your_openai_key_here
ANTHROPIC_API_KEY=your_anthropic_key_here
```

**Important**: Keep `.env` local and do not commit it.

### 3. Verify Template

Ensure the template file exists at:
```
json_generator/template.json
```

### 4. Verify Excel File

Ensure the species list Excel file exists at the project root:
```
Species initial list.xlsx
```

## Usage

### Process All Species

```bash
python main.py
```

### Process Specific Species

```bash
python main.py --species "Aquilegia canadensis" "Asclepias tuberosa"
```

### Skip Already Processed Species

```bash
python main.py --skip-existing
```

### Dry Run (Preview Only)

```bash
python main.py --dry-run
```

### Verbose Logging

```bash
python main.py --verbose
```

### All Options

```bash
python main.py --help
```

## Command Line Arguments

| Argument | Default | Description |
|----------|---------|-------------|
| `--template` | `.../JSON/template.json` | Path to JSON template |
| `--excel` | `.../Species initial list.xlsx` | Path to Excel file |
| `--pdf-dir` | `.../BioPassage` | Base directory for PDFs |
| `--output-dir` | `.../JSON_allspecies` | Output directory |
| `--log-dir` | `.../JSON/logs` | Log directory |
| `--species` | All | Specific species to process |
| `--skip-existing` | False | Skip existing JSON files |
| `--dry-run` | False | Preview without processing |
| `--verbose` | False | Enable debug logging |
| `--max-iterations` | 3 | Max validation iterations |
| `--confidence-threshold` | 0.90 | Min confidence to accept |
| `--openai-model` | gpt-4o | OpenAI model |
| `--anthropic-model` | claude-sonnet-4-20250514 | Anthropic generator model |
| `--validator-model` | claude-sonnet-4-20250514 | Anthropic validator model |

## Workflow Details

### Step 1: Excel Parsing
- Reads all sheets in the Excel file
- Extracts species names from "Scientific Name" column
- Normalizes names (trim, proper case)
- Removes duplicates

### Step 2: PDF Discovery
- Searches recursively for PDFs containing the species name
- Matches various filename patterns (underscores, hyphens)
- Case-insensitive matching

### Step 3: PDF Extraction
- Extracts full text from all matching PDFs
- Preserves source filename and page numbers
- Aggregates into a single evidence bundle

### Step 4: Parallel JSON Generation
- LLM 1 (GPT) generates `json_a` from evidence
- LLM 2 (Claude Sonnet) generates `json_b` independently
- Both follow the template strictly
- Use `null` for missing data

### Step 5: Validation & Finalization
- Claude Opus receives both JSONs + evidence
- Compares field-by-field
- Resolves conflicts using PDF evidence
- Normalizes formatting
- Produces final authoritative JSON

### Step 6: Iteration (if needed)
- If confidence < 0.90: regenerate with feedback
- Maximum 3 iterations
- Best result saved after max iterations

## Output Format

### Species JSON
Each species gets a JSON file in `JSON_allspecies/`:
```json
{
  "scientific_name": "Aquilegia canadensis",
  "common_name": "Red columbine",
  "traits": { ... },
  "care_summary": "...",
  "description": "...",
  ...
}
```

### Validation Report (Logged)
```json
{
  "status": "APPROVED",
  "resolved_conflicts": [...],
  "confidence_score": 0.95,
  "iterations_used": 1
}
```

### Processing Summary
A `processing_summary.json` is generated with:
- Total species processed
- Success/failure counts
- Processing times
- Any errors encountered

## Logging

Logs are stored in `JSON/logs/` with timestamps:
- `species_generation_YYYYMMDD_HHMMSS.log`

Log levels:
- **INFO**: Processing steps and results
- **WARNING**: Non-fatal issues (no PDFs, low confidence)
- **ERROR**: Failures and exceptions
- **DEBUG**: Detailed LLM prompts/responses (verbose mode)

## Error Handling

The system handles:
- Missing PDFs → Logs warning, skips species
- Corrupt PDFs → Logs error, continues with other PDFs
- API failures → Retries, logs errors
- Invalid JSON → Attempts extraction, uses fallback
- Validation deadlocks → Returns best available result

## Rules

1. **No hallucination**: Only data from PDF evidence
2. **Null over guessing**: Use `null` for missing fields
3. **Template compliance**: Exact structure match
4. **Auditability**: All decisions logged
5. **Reproducibility**: Deterministic with same inputs

## Troubleshooting

### API Key Errors
Ensure `.env` file exists and contains valid keys.

### No PDFs Found
Check that PDF filenames contain the species name (with underscores).

### Low Confidence Scores
May indicate:
- Insufficient PDF evidence
- Conflicting information in sources
- Complex species data

### Memory Issues
For large PDF collections, process species in batches:
```bash
python main.py --species "Species1" "Species2" "Species3"
```

## License

Internal use for Pollinator Yard project.
