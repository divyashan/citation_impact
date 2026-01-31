"""
Normalize citation data from different APIs into a unified schema.

This script reads raw citation data from Semantic Scholar, PubMed, and OpenAlex,
and transforms them into a common format for deduplication and analysis.
"""

import json
import sys
import uuid
from pathlib import Path
from typing import Dict, List, Any, Optional
from collections import defaultdict

import yaml

# Add parent directory to path to import utils
sys.path.append(str(Path(__file__).parent.parent))

from utils.logging_config import setup_logging, get_logger

logger = get_logger(__name__)


def load_config() -> dict:
    """Load configuration from config.yaml."""
    config_path = Path(__file__).parent.parent / "config.yaml"
    with open(config_path, 'r') as f:
        return yaml.safe_load(f)


def load_jsonl(file_path: Path) -> List[Dict[str, Any]]:
    """
    Load data from JSON Lines file.

    Args:
        file_path: Path to JSONL file

    Returns:
        List of dictionaries
    """
    if not file_path.exists():
        logger.warning(f"File not found: {file_path}")
        return []

    data = []
    with open(file_path, 'r') as f:
        for line_num, line in enumerate(f, 1):
            try:
                data.append(json.loads(line.strip()))
            except json.JSONDecodeError as e:
                logger.error(f"Error parsing line {line_num} in {file_path}: {e}")
    return data


def save_jsonl(file_path: Path, data: List[Dict[str, Any]]):
    """
    Save data to JSON Lines file.

    Args:
        file_path: Path to output file
        data: List of dictionaries to save
    """
    file_path.parent.mkdir(parents=True, exist_ok=True)
    with open(file_path, 'w') as f:
        for item in data:
            f.write(json.dumps(item) + '\n')


def normalize_semantic_scholar(paper: Dict[str, Any]) -> Dict[str, Any]:
    """
    Normalize Semantic Scholar paper format.

    Args:
        paper: Raw Semantic Scholar paper data

    Returns:
        Normalized paper dictionary
    """
    # Extract external IDs
    external_ids = paper.get('externalIds', {}) or {}

    # Extract authors
    authors = []
    for author in paper.get('authors', []) or []:
        if isinstance(author, dict):
            author_name = author.get('name', '')
            if author_name:
                authors.append(author_name)
        elif isinstance(author, str):
            authors.append(author)

    return {
        'paper_id': str(uuid.uuid4()),
        'title': paper.get('title') or '',
        'abstract': paper.get('abstract') or None,
        'year': paper.get('year'),
        'authors': authors,
        'venue': paper.get('venue') or None,
        'citation_count': paper.get('citationCount'),
        'external_ids': {
            'doi': external_ids.get('DOI'),
            'pmid': external_ids.get('PubMed'),
            'semantic_scholar_id': paper.get('paperId'),
            'openalex_id': None
        },
        'source_api': 'semantic_scholar',
        'raw_data': paper
    }


def normalize_pubmed(paper: Dict[str, Any]) -> Dict[str, Any]:
    """
    Normalize PubMed paper format.

    Args:
        paper: Raw PubMed paper data

    Returns:
        Normalized paper dictionary
    """
    # PubMed data structure varies, handle common formats
    # Extract DOI if present
    doi = None
    if 'doi' in paper:
        doi = paper['doi']
    elif 'article_ids' in paper and isinstance(paper['article_ids'], dict):
        doi = paper['article_ids'].get('doi')

    # Extract PMID
    pmid = paper.get('pmid') or paper.get('pubmed_id')

    # Extract authors
    authors = paper.get('authors', []) or []
    if isinstance(authors, list):
        authors = [a if isinstance(a, str) else str(a) for a in authors]
    else:
        authors = []

    # Extract year
    year = paper.get('year') or paper.get('publication_date', {}).get('year')
    if isinstance(year, str) and year.isdigit():
        year = int(year)

    return {
        'paper_id': str(uuid.uuid4()),
        'title': paper.get('title') or '',
        'abstract': paper.get('abstract') or None,
        'year': year,
        'authors': authors,
        'venue': paper.get('journal') or paper.get('publication') or None,
        'citation_count': None,  # PubMed doesn't provide citation counts
        'external_ids': {
            'doi': doi,
            'pmid': str(pmid) if pmid else None,
            'semantic_scholar_id': None,
            'openalex_id': None
        },
        'source_api': 'pubmed',
        'raw_data': paper
    }


def normalize_openalex(work: Dict[str, Any]) -> Dict[str, Any]:
    """
    Normalize OpenAlex work format.

    Args:
        work: Raw OpenAlex work data

    Returns:
        Normalized paper dictionary
    """
    # Extract OpenAlex ID
    openalex_id = work.get('id', '').split('/')[-1] if work.get('id') else None

    # Extract external IDs
    doi = work.get('doi', '').replace('https://doi.org/', '') if work.get('doi') else None

    # Extract PMID from IDs
    pmid = None
    ids = work.get('ids', {}) or {}
    if 'pmid' in ids:
        pmid_url = ids['pmid']
        if pmid_url:
            pmid = pmid_url.split('/')[-1]

    # Extract authors
    authors = []
    authorships = work.get('authorships', []) or []
    for authorship in authorships:
        author = authorship.get('author', {})
        if author and 'display_name' in author:
            authors.append(author['display_name'])

    # Extract venue (primary location)
    venue = None
    primary_location = work.get('primary_location', {}) or {}
    source = primary_location.get('source', {}) or {}
    venue = source.get('display_name')

    # Extract abstract (may not always be available)
    abstract = None
    abstract_inverted_index = work.get('abstract_inverted_index')
    if abstract_inverted_index and isinstance(abstract_inverted_index, dict):
        # Reconstruct abstract from inverted index
        words = [''] * 1000  # Reasonable max length
        for word, positions in abstract_inverted_index.items():
            for pos in positions:
                if pos < len(words):
                    words[pos] = word
        abstract = ' '.join(w for w in words if w)
    elif 'abstract' in work:
        abstract = work['abstract']

    return {
        'paper_id': str(uuid.uuid4()),
        'title': work.get('title') or work.get('display_name') or '',
        'abstract': abstract,
        'year': work.get('publication_year'),
        'authors': authors,
        'venue': venue,
        'citation_count': work.get('cited_by_count'),
        'external_ids': {
            'doi': doi,
            'pmid': pmid,
            'semantic_scholar_id': None,
            'openalex_id': openalex_id
        },
        'source_api': 'openalex',
        'raw_data': work
    }


def calculate_statistics(normalized_papers: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Calculate normalization statistics.

    Args:
        normalized_papers: List of normalized papers

    Returns:
        Statistics dictionary
    """
    stats = {
        'total_papers': len(normalized_papers),
        'by_source': defaultdict(int),
        'field_completeness': {
            'title': 0,
            'abstract': 0,
            'year': 0,
            'authors': 0,
            'venue': 0,
            'doi': 0,
            'pmid': 0
        },
        'year_range': {
            'min': None,
            'max': None
        }
    }

    years = []

    for paper in normalized_papers:
        # Count by source
        stats['by_source'][paper['source_api']] += 1

        # Field completeness
        if paper.get('title'):
            stats['field_completeness']['title'] += 1
        if paper.get('abstract'):
            stats['field_completeness']['abstract'] += 1
        if paper.get('year'):
            stats['field_completeness']['year'] += 1
            years.append(paper['year'])
        if paper.get('authors'):
            stats['field_completeness']['authors'] += 1
        if paper.get('venue'):
            stats['field_completeness']['venue'] += 1
        if paper.get('external_ids', {}).get('doi'):
            stats['field_completeness']['doi'] += 1
        if paper.get('external_ids', {}).get('pmid'):
            stats['field_completeness']['pmid'] += 1

    # Calculate percentages
    total = stats['total_papers']
    if total > 0:
        for field in stats['field_completeness']:
            count = stats['field_completeness'][field]
            stats['field_completeness'][field] = {
                'count': count,
                'percentage': round(100 * count / total, 2)
            }

    # Year range
    if years:
        stats['year_range']['min'] = min(years)
        stats['year_range']['max'] = max(years)

    return dict(stats)


def main():
    """Main entry point for data normalization."""
    # Load configuration
    config = load_config()

    # Setup logging
    setup_logging(
        level=config['logging']['level'],
        log_to_file=config['logging']['log_to_file'],
        log_to_console=config['logging']['log_to_console']
    )

    logger.info("="*60)
    logger.info("Citation Data Normalization")
    logger.info("="*60)

    # Setup paths
    raw_data_path = Path(config['paths']['raw'])
    interim_path = Path(config['paths']['interim'])

    # Load raw data from all sources
    logger.info("\nLoading raw data...")

    ss_data = load_jsonl(raw_data_path / 'semantic_scholar' / 'citations.jsonl')
    logger.info(f"Loaded {len(ss_data)} papers from Semantic Scholar")

    pm_data = load_jsonl(raw_data_path / 'pubmed' / 'citations.jsonl')
    logger.info(f"Loaded {len(pm_data)} papers from PubMed")

    openalex_data = load_jsonl(raw_data_path / 'openalex' / 'citations.jsonl')
    logger.info(f"Loaded {len(openalex_data)} papers from OpenAlex")

    # Normalize data
    logger.info("\nNormalizing data...")

    normalized_papers = []

    # Normalize Semantic Scholar
    logger.info("Normalizing Semantic Scholar papers...")
    for paper in ss_data:
        try:
            normalized = normalize_semantic_scholar(paper)
            normalized_papers.append(normalized)
        except Exception as e:
            logger.error(f"Error normalizing Semantic Scholar paper: {e}")
            logger.debug(f"Problematic paper: {paper}")

    # Normalize PubMed
    logger.info("Normalizing PubMed papers...")
    for paper in pm_data:
        try:
            normalized = normalize_pubmed(paper)
            normalized_papers.append(normalized)
        except Exception as e:
            logger.error(f"Error normalizing PubMed paper: {e}")
            logger.debug(f"Problematic paper: {paper}")

    # Normalize OpenAlex
    logger.info("Normalizing OpenAlex papers...")
    for work in openalex_data:
        try:
            normalized = normalize_openalex(work)
            normalized_papers.append(normalized)
        except Exception as e:
            logger.error(f"Error normalizing OpenAlex work: {e}")
            logger.debug(f"Problematic work: {work}")

    # Save normalized data
    output_path = interim_path / 'normalized_citations.jsonl'
    save_jsonl(output_path, normalized_papers)
    logger.info(f"\nSaved {len(normalized_papers)} normalized papers to {output_path}")

    # Calculate and save statistics
    stats = calculate_statistics(normalized_papers)
    stats_path = interim_path / 'normalization_stats.json'
    with open(stats_path, 'w') as f:
        json.dump(stats, f, indent=2)

    # Print summary
    logger.info("\n" + "="*60)
    logger.info("Normalization Summary")
    logger.info("="*60)
    logger.info(f"Total papers normalized: {stats['total_papers']}")
    logger.info("\nPapers by source:")
    for source, count in stats['by_source'].items():
        logger.info(f"  {source}: {count}")

    logger.info("\nField completeness:")
    for field, data in stats['field_completeness'].items():
        logger.info(f"  {field}: {data['count']} ({data['percentage']}%)")

    if stats['year_range']['min'] and stats['year_range']['max']:
        logger.info(f"\nYear range: {stats['year_range']['min']} - {stats['year_range']['max']}")

    logger.info("="*60)
    logger.info(f"Statistics saved to: {stats_path}")
    logger.info("="*60)

    return 0


if __name__ == "__main__":
    sys.exit(main())
