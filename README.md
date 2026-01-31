# MIMIC-III Citation Analysis Project

This project collects and analyzes citations of the MIMIC-III paper across multiple academic databases (Semantic Scholar, PubMed, OpenAlex) to understand research trends, usage patterns, and impact over time.

## Project Status

**✅ Completed: Phases 1-3**
- Phase 1: Data Collection (ID resolution + citation collection)
- Phase 2: Data Normalization
- Phase 3: Deduplication

**⏳ Pending: Phases 4-7**
- Phase 4: Domain Classification
- Phase 5: Usage Pattern Extraction
- Phase 6: Statistical Aggregation
- Phase 7: Visualization Notebook

## Project Structure

```
mimic_project/
├── config.yaml                          # Main configuration file
├── requirements.txt                     # Python dependencies
│
├── scripts/                             # Executable scripts
│   ├── resolve_paper_ids.py             # ✅ Phase 1.1: Resolve MIMIC-III IDs
│   ├── collect_citations.py             # ✅ Phase 1.2: Collect citation data
│   ├── normalize_data.py                # ✅ Phase 2: Normalize to unified schema
│   └── run_pipeline.py                  # ✅ Master orchestration script
│
├── analysis/                            # Analysis modules
│   └── deduplication.py                 # ✅ Phase 3: Deduplication logic
│
├── utils/                               # Utility modules
│   ├── api_clients.py                   # API client implementations
│   ├── cache_manager.py                 # Caching utilities
│   └── logging_config.py                # Logging configuration
│
├── data/
│   ├── raw/                             # Raw API responses (JSONL)
│   │   ├── semantic_scholar/citations.jsonl
│   │   ├── pubmed/citations.jsonl
│   │   └── openalex/citations.jsonl
│   ├── interim/                         # Intermediate processing
│   │   ├── mimic_paper_ids.json         # Resolved IDs
│   │   ├── normalized_citations.jsonl   # Normalized papers
│   │   └── checkpoints/                 # Collection checkpoints
│   ├── processed/                       # Final processed data
│   │   ├── deduplicated_citations.jsonl # Unique papers
│   │   └── deduplication_stats.json     # Dedup statistics
│   └── cache/                           # API response cache
│
├── notebooks/                           # Jupyter notebooks (pending)
├── outputs/                             # Output files
│   └── figures/                         # Visualizations (pending)
└── logs/                                # Log files
```

## Setup

### 1. Install Dependencies

```bash
pip install -r requirements.txt
```

### 2. Configure APIs

Edit `config.yaml` and update the email addresses for PubMed and OpenAlex:

```yaml
apis:
  pubmed:
    email: "your.email@cornell.edu"  # REQUIRED by PubMed

  openalex:
    email: "your.email@cornell.edu"  # For polite pool access
```

Optional: Add API keys for higher rate limits:
- Semantic Scholar: 1000 req/s (vs 100 without key)
- PubMed: 10 req/s (vs 3 without key)

## Usage

### Option 1: Run Complete Pipeline

Execute all phases (1-3) in sequence:

```bash
python scripts/run_pipeline.py
```

This will:
1. ✅ Resolve MIMIC-III paper IDs across all three APIs
2. ✅ Collect all citing papers from each API
3. ✅ Normalize data into unified schema
4. ✅ Deduplicate papers across sources

### Option 2: Run Individual Scripts

Execute each phase separately:

```bash
# Phase 1: Resolve IDs
python scripts/resolve_paper_ids.py

# Phase 1: Collect citations
python scripts/collect_citations.py

# Phase 2: Normalize data
python scripts/normalize_data.py

# Phase 3: Deduplicate
python analysis/deduplication.py
```

## Implementation Details

### Phase 1: Data Collection

**Script**: `scripts/resolve_paper_ids.py`
- Uses MIMIC-III DOI (10.1038/sdata.2016.35) to resolve paper IDs
- Queries Semantic Scholar and OpenAlex APIs
- Saves resolved IDs to `data/interim/mimic_paper_ids.json`

**Script**: `scripts/collect_citations.py`
- Collects all papers citing MIMIC-III from three sources
- Implements checkpointing every 100 papers (resume capability)
- Saves raw API responses to `data/raw/{api}/citations.jsonl`
- Expected runtime: 2-4 hours (depends on citation count)

**Features**:
- Rate limiting respects API limits
- Automatic caching of API responses (30-day expiration)
- Exponential backoff with retry logic
- Progress tracking with detailed logging

### Phase 2: Data Normalization

**Script**: `scripts/normalize_data.py`
- Transforms API-specific formats into unified schema
- Generates UUID for each paper
- Handles missing fields gracefully
- Saves to `data/interim/normalized_citations.jsonl`

**Unified Schema**:
```python
{
    "paper_id": str,           # UUID
    "title": str,
    "abstract": str,
    "year": int,
    "authors": List[str],
    "venue": str,
    "citation_count": int,
    "external_ids": {
        "doi": str,
        "pmid": str,
        "semantic_scholar_id": str,
        "openalex_id": str
    },
    "source_api": str,         # semantic_scholar/pubmed/openalex
    "raw_data": dict          # Original API response
}
```

### Phase 3: Deduplication

**Script**: `analysis/deduplication.py`
- Identifies duplicates using exact ID matching and fuzzy title matching
- Merges duplicate records preserving all IDs
- Priority order: DOI > PMID > Semantic Scholar ID > OpenAlex ID
- Fuzzy matching threshold: 0.90 (configurable)
- Saves deduplicated data to `data/processed/deduplicated_citations.jsonl`

**Deduplication Strategy**:
1. **Exact ID matching**: Build lookup tables for each ID type
2. **Fuzzy title matching**: Use fuzzywuzzy with token_sort_ratio
3. **Merge logic**: Prefer Semantic Scholar > OpenAlex > PubMed
4. **Quality**: Preserve all IDs, use most complete metadata

**Expected Results**:
- Deduplication rate: 15-30% (typical overlap between sources)
- Statistics saved to `data/processed/deduplication_stats.json`

## Configuration

All parameters are configurable in `config.yaml`:

- **API settings**: Rate limits, timeouts, fields to retrieve
- **Collection parameters**: Batch size, retry attempts, checkpoint interval
- **Deduplication**: Fuzzy matching thresholds, ID priority order
- **Analysis**: Domain categories, usage pattern keywords
- **Paths**: Data directories, output locations

## Logging

Logs are saved to `logs/` directory with timestamps. Configure logging level in `config.yaml`:

```yaml
logging:
  level: "INFO"  # DEBUG, INFO, WARNING, ERROR, CRITICAL
  log_to_file: true
  log_to_console: true
```

## Data Quality

### Expected Completeness
- **Title**: ~99% (nearly all papers have titles)
- **Abstract**: ~70-80% (some papers have no abstract in APIs)
- **Year**: ~95% (most papers have publication year)
- **DOI**: ~70-85% (varies by source)
- **PMID**: ~40-60% (only biomedical papers)

### Checkpointing
Collection scripts implement checkpointing to allow resuming if interrupted:
- Checkpoints saved every 100 papers
- Stored in `data/interim/checkpoints/`
- Automatically resume from last checkpoint on restart

### Caching
All API responses are cached for 30 days:
- Cache location: `data/cache/`
- Reduces redundant API calls
- Respects rate limits

## Troubleshooting

### API Errors

**Rate limit exceeded**:
- Scripts automatically handle rate limiting with exponential backoff
- Consider adding API keys for higher limits

**Connection timeout**:
- Increase timeout in `config.yaml` (default: 30 seconds)
- Check network connectivity

**Authentication error (PubMed)**:
- Ensure email is configured in `config.yaml`
- PubMed requires a valid email address

### Data Issues

**No citations collected**:
- Check that `resolve_paper_ids.py` successfully resolved IDs
- Review `data/interim/mimic_paper_ids.json`
- Check API status (may be temporarily down)

**Missing data directory**:
- Directories are created automatically on first run
- Ensure write permissions for project directory

**Deduplication rate too high/low**:
- Adjust `fuzzy_title_threshold` in `config.yaml` (default: 0.90)
- Higher threshold = fewer duplicates marked (more conservative)
- Lower threshold = more duplicates marked (more aggressive)

## Next Steps

After completing Phases 1-3, continue with:

### Phase 4: Domain Classification
- Implement keyword-based classification
- Optional: Add SPECTER embeddings for semantic similarity
- Classify papers into 10 domain categories

### Phase 5: Usage Pattern Extraction
- Extract preprocessing techniques
- Identify clinical tasks (mortality, sepsis, etc.)
- Track model usage (LSTM, transformers, etc.)

### Phase 6: Statistical Aggregation
- Compute citation trends over time
- Analyze publication venues
- Generate usage pattern statistics

### Phase 7: Visualization Notebook
- Create comprehensive Jupyter notebook
- Visualize citation growth trends
- Analyze usage patterns and methodologies
- Publication venue analysis

## Research Questions

This project aims to answer:

1. **Citation Growth Trends**: How has MIMIC-III's research impact grown over time?
2. **Usage Patterns**: What tasks, models, and methods do researchers use with MIMIC-III?
3. **Publication Venues**: Which journals and conferences cite MIMIC-III most?

## References

- **MIMIC-III Paper**: Johnson et al., "MIMIC-III, a freely accessible critical care database," Scientific Data, 2016. DOI: 10.1038/sdata.2016.35
- **Semantic Scholar API**: https://api.semanticscholar.org/
- **PubMed E-utilities**: https://www.ncbi.nlm.nih.gov/books/NBK25501/
- **OpenAlex API**: https://docs.openalex.org/

## License

This project is for research and educational purposes. Please ensure compliance with API terms of service and rate limits.
