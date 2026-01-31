"""
Collect citation data from Semantic Scholar, PubMed, and OpenAlex APIs.

This script collects all papers citing MIMIC-III from three different sources,
with checkpointing and progress tracking for reliable data collection.
"""

import json
import sys
from pathlib import Path
from typing import Dict, List, Any
from datetime import datetime

import yaml
from tqdm import tqdm

# Add parent directory to path to import utils
sys.path.append(str(Path(__file__).parent.parent))

from utils.api_clients import SemanticScholarClient, PubMedClient, OpenAlexClient
from utils.logging_config import setup_logging, get_logger

logger = get_logger(__name__)


def load_config() -> dict:
    """Load configuration from config.yaml."""
    config_path = Path(__file__).parent.parent / "config.yaml"
    with open(config_path, 'r') as f:
        return yaml.safe_load(f)


def load_resolved_ids(config: dict) -> dict:
    """
    Load resolved paper IDs from file.

    Args:
        config: Configuration dictionary

    Returns:
        Dictionary with resolved IDs
    """
    ids_path = Path(config['paths']['interim']) / 'mimic_paper_ids.json'
    if not ids_path.exists():
        logger.error(f"Resolved IDs file not found: {ids_path}")
        logger.error("Please run resolve_paper_ids.py first")
        sys.exit(1)

    with open(ids_path, 'r') as f:
        return json.load(f)


def save_checkpoint(checkpoint_path: Path, data: dict):
    """
    Save checkpoint data.

    Args:
        checkpoint_path: Path to checkpoint file
        data: Checkpoint data
    """
    checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
    with open(checkpoint_path, 'w') as f:
        json.dump(data, f, indent=2)


def load_checkpoint(checkpoint_path: Path) -> dict:
    """
    Load checkpoint data if it exists.

    Args:
        checkpoint_path: Path to checkpoint file

    Returns:
        Checkpoint data or empty dict
    """
    if checkpoint_path.exists():
        with open(checkpoint_path, 'r') as f:
            return json.load(f)
    return {}


def save_citations_jsonl(output_path: Path, citations: List[Dict[str, Any]], mode: str = 'a'):
    """
    Save citations to JSON Lines file.

    Args:
        output_path: Path to output file
        citations: List of citation dictionaries
        mode: File mode ('w' for write, 'a' for append)
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, mode) as f:
        for citation in citations:
            f.write(json.dumps(citation) + '\n')


def collect_semantic_scholar_citations(
    client: SemanticScholarClient,
    paper_id: str,
    output_path: Path,
    checkpoint_path: Path,
    checkpoint_interval: int
) -> int:
    """
    Collect citations from Semantic Scholar.

    Args:
        client: Semantic Scholar API client
        paper_id: Semantic Scholar paper ID
        output_path: Path to output JSONL file
        checkpoint_path: Path to checkpoint file
        checkpoint_interval: Save checkpoint every N papers

    Returns:
        Number of citations collected
    """
    logger.info("="*60)
    logger.info("Collecting citations from Semantic Scholar")
    logger.info("="*60)

    # Load checkpoint if exists
    checkpoint = load_checkpoint(checkpoint_path)
    start_offset = checkpoint.get('semantic_scholar_offset', 0)

    if start_offset > 0:
        logger.info(f"Resuming from offset {start_offset}")

    all_citations = []
    offset = start_offset
    limit = 1000  # Max per request
    total_collected = 0

    try:
        # First, get total count estimate
        first_batch = client.get_citing_papers(paper_id, limit=1, offset=0)
        logger.info(f"Starting collection from offset {offset}")

        while True:
            logger.info(f"Fetching citations at offset {offset}")
            citations = client.get_citing_papers(paper_id, limit=limit, offset=offset)

            if not citations:
                logger.info("No more citations to fetch")
                break

            all_citations.extend(citations)
            total_collected += len(citations)

            # Save to file in batches
            if len(all_citations) >= checkpoint_interval:
                mode = 'w' if offset == start_offset else 'a'
                save_citations_jsonl(output_path, all_citations, mode=mode)
                logger.info(f"Saved {len(all_citations)} citations to file")

                # Save checkpoint
                checkpoint['semantic_scholar_offset'] = offset + len(citations)
                checkpoint['semantic_scholar_collected'] = total_collected
                checkpoint['last_update'] = datetime.now().isoformat()
                save_checkpoint(checkpoint_path, checkpoint)

                all_citations = []  # Clear buffer

            if len(citations) < limit:
                # Last page
                break

            offset += limit

        # Save remaining citations
        if all_citations:
            mode = 'w' if total_collected == len(all_citations) else 'a'
            save_citations_jsonl(output_path, all_citations, mode=mode)

        logger.info(f"Total Semantic Scholar citations collected: {total_collected}")
        return total_collected

    except Exception as e:
        logger.error(f"Error collecting Semantic Scholar citations: {e}")
        # Save what we have so far
        if all_citations:
            mode = 'w' if offset == start_offset else 'a'
            save_citations_jsonl(output_path, all_citations, mode=mode)
        # Save checkpoint
        checkpoint['semantic_scholar_offset'] = offset
        checkpoint['semantic_scholar_collected'] = total_collected
        checkpoint['last_update'] = datetime.now().isoformat()
        checkpoint['error'] = str(e)
        save_checkpoint(checkpoint_path, checkpoint)
        raise


def collect_pubmed_citations(
    client: PubMedClient,
    pmid: str,
    output_path: Path
) -> int:
    """
    Collect citations from PubMed.

    Note: PubMed doesn't have a direct citation API, so this uses text search.

    Args:
        client: PubMed API client
        pmid: PubMed ID
        output_path: Path to output JSONL file

    Returns:
        Number of citations collected
    """
    logger.info("="*60)
    logger.info("Collecting citations from PubMed")
    logger.info("="*60)

    try:
        citations = client.get_citing_papers(pmid)
        save_citations_jsonl(output_path, citations, mode='w')
        logger.info(f"Total PubMed citations collected: {len(citations)}")
        return len(citations)
    except Exception as e:
        logger.error(f"Error collecting PubMed citations: {e}")
        raise


def collect_openalex_citations(
    client: OpenAlexClient,
    openalex_id: str,
    output_path: Path,
    checkpoint_path: Path,
    checkpoint_interval: int
) -> int:
    """
    Collect citations from OpenAlex.

    Args:
        client: OpenAlex API client
        openalex_id: OpenAlex work ID
        output_path: Path to output JSONL file
        checkpoint_path: Path to checkpoint file
        checkpoint_interval: Save checkpoint every N papers

    Returns:
        Number of citations collected
    """
    logger.info("="*60)
    logger.info("Collecting citations from OpenAlex")
    logger.info("="*60)

    # Load checkpoint if exists
    checkpoint = load_checkpoint(checkpoint_path)
    cursor = checkpoint.get('openalex_cursor', '*')

    if cursor != '*':
        logger.info(f"Resuming from cursor {cursor}")

    all_citations = []
    total_collected = checkpoint.get('openalex_collected', 0)

    try:
        while cursor:
            logger.info(f"Fetching citations with cursor {cursor}")
            result = client.get_citing_works(openalex_id, cursor=cursor)
            works = result['works']

            if not works:
                logger.info("No more citations to fetch")
                break

            all_citations.extend(works)
            total_collected += len(works)

            # Save to file in batches
            if len(all_citations) >= checkpoint_interval:
                mode = 'w' if total_collected == len(all_citations) else 'a'
                save_citations_jsonl(output_path, all_citations, mode=mode)
                logger.info(f"Saved {len(all_citations)} citations to file")

                # Save checkpoint
                checkpoint['openalex_cursor'] = result['next_cursor']
                checkpoint['openalex_collected'] = total_collected
                checkpoint['last_update'] = datetime.now().isoformat()
                save_checkpoint(checkpoint_path, checkpoint)

                all_citations = []  # Clear buffer

            cursor = result['next_cursor']

        # Save remaining citations
        if all_citations:
            mode = 'w' if total_collected == len(all_citations) else 'a'
            save_citations_jsonl(output_path, all_citations, mode=mode)

        logger.info(f"Total OpenAlex citations collected: {total_collected}")
        return total_collected

    except Exception as e:
        logger.error(f"Error collecting OpenAlex citations: {e}")
        # Save what we have so far
        if all_citations:
            mode = 'w' if total_collected == len(all_citations) else 'a'
            save_citations_jsonl(output_path, all_citations, mode=mode)
        # Save checkpoint
        if 'next_cursor' in locals():
            checkpoint['openalex_cursor'] = cursor
        checkpoint['openalex_collected'] = total_collected
        checkpoint['last_update'] = datetime.now().isoformat()
        checkpoint['error'] = str(e)
        save_checkpoint(checkpoint_path, checkpoint)
        raise


def main():
    """Main entry point for citation collection."""
    # Load configuration
    config = load_config()

    # Setup logging
    setup_logging(
        level=config['logging']['level'],
        log_to_file=config['logging']['log_to_file'],
        log_to_console=config['logging']['log_to_console']
    )

    logger.info("="*60)
    logger.info("MIMIC-III Citation Collection")
    logger.info("="*60)

    # Load resolved IDs
    resolved_ids = load_resolved_ids(config)
    mimic_paper = resolved_ids['mimic_paper']

    logger.info(f"MIMIC-III Paper: {mimic_paper['title']}")
    logger.info(f"DOI: {mimic_paper['doi']}")
    logger.info(f"Semantic Scholar ID: {mimic_paper['semantic_scholar_id']}")
    logger.info(f"OpenAlex ID: {mimic_paper['openalex_id']}")

    # Setup paths
    raw_data_path = Path(config['paths']['raw'])
    interim_path = Path(config['paths']['interim'])
    checkpoint_path = interim_path / 'checkpoints' / 'collection_checkpoint.json'

    # Initialize API clients
    logger.info("\nInitializing API clients...")

    ss_config = config['apis']['semantic_scholar']
    ss_client = SemanticScholarClient(
        api_key=ss_config.get('api_key'),
        rate_limit=ss_config['rate_limit'],
        fields=ss_config['fields'],
        timeout=ss_config['timeout'],
        cache_expire_days=config['collection']['cache_expire_days']
    )

    pm_config = config['apis']['pubmed']
    pm_client = PubMedClient(
        email=pm_config['email'],
        api_key=pm_config.get('api_key'),
        rate_limit=pm_config['rate_limit'],
        tool=pm_config['tool'],
        timeout=pm_config['timeout'],
        cache_expire_days=config['collection']['cache_expire_days']
    )

    openalex_config = config['apis']['openalex']
    openalex_client = OpenAlexClient(
        email=openalex_config['email'],
        rate_limit=openalex_config['rate_limit'],
        per_page=openalex_config['per_page'],
        timeout=openalex_config['timeout'],
        cache_expire_days=config['collection']['cache_expire_days']
    )

    checkpoint_interval = config['collection']['checkpoint_interval']
    collection_stats = {}

    # Collect from Semantic Scholar
    try:
        ss_output = raw_data_path / 'semantic_scholar' / 'citations.jsonl'
        ss_count = collect_semantic_scholar_citations(
            ss_client,
            mimic_paper['semantic_scholar_id'],
            ss_output,
            checkpoint_path,
            checkpoint_interval
        )
        collection_stats['semantic_scholar'] = {
            'count': ss_count,
            'output': str(ss_output)
        }
    except Exception as e:
        logger.error(f"Failed to collect Semantic Scholar citations: {e}")
        collection_stats['semantic_scholar'] = {'error': str(e)}

    # Collect from PubMed
    try:
        pm_output = raw_data_path / 'pubmed' / 'citations.jsonl'
        pm_count = collect_pubmed_citations(
            pm_client,
            mimic_paper['pmid'],
            pm_output
        )
        collection_stats['pubmed'] = {
            'count': pm_count,
            'output': str(pm_output)
        }
    except Exception as e:
        logger.error(f"Failed to collect PubMed citations: {e}")
        collection_stats['pubmed'] = {'error': str(e)}

    # Collect from OpenAlex
    try:
        openalex_output = raw_data_path / 'openalex' / 'citations.jsonl'
        openalex_count = collect_openalex_citations(
            openalex_client,
            mimic_paper['openalex_id'],
            openalex_output,
            checkpoint_path,
            checkpoint_interval
        )
        collection_stats['openalex'] = {
            'count': openalex_count,
            'output': str(openalex_output)
        }
    except Exception as e:
        logger.error(f"Failed to collect OpenAlex citations: {e}")
        collection_stats['openalex'] = {'error': str(e)}

    # Save collection statistics
    stats_path = interim_path / 'collection_stats.json'
    collection_stats['collection_date'] = datetime.now().isoformat()
    with open(stats_path, 'w') as f:
        json.dump(collection_stats, f, indent=2)

    # Print summary
    logger.info("\n" + "="*60)
    logger.info("Collection Summary")
    logger.info("="*60)

    total_citations = 0
    for api, stats in collection_stats.items():
        if api == 'collection_date':
            continue
        if 'error' in stats:
            logger.error(f"{api}: ERROR - {stats['error']}")
        else:
            count = stats['count']
            total_citations += count
            logger.info(f"{api}: {count} citations")
            logger.info(f"  Output: {stats['output']}")

    logger.info("="*60)
    logger.info(f"Total citations collected: {total_citations}")
    logger.info(f"Statistics saved to: {stats_path}")
    logger.info("="*60)

    return 0


if __name__ == "__main__":
    sys.exit(main())
