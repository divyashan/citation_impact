"""
Resolve MIMIC-III paper IDs across all API systems.

This script uses the MIMIC-III DOI to look up paper IDs in Semantic Scholar,
PubMed, and OpenAlex APIs, then saves the resolved IDs for use in citation collection.
"""

import json
import sys
from pathlib import Path

import yaml

# Add parent directory to path to import utils
sys.path.append(str(Path(__file__).parent.parent))

from utils.api_clients import SemanticScholarClient, OpenAlexClient
from utils.logging_config import setup_logging, get_logger

logger = get_logger(__name__)


def load_config() -> dict:
    """Load configuration from config.yaml."""
    config_path = Path(__file__).parent.parent / "config.yaml"
    with open(config_path, 'r') as f:
        return yaml.safe_load(f)


def resolve_semantic_scholar_id(client: SemanticScholarClient, doi: str) -> dict:
    """
    Resolve Semantic Scholar paper ID from DOI.

    Args:
        client: Semantic Scholar API client
        doi: DOI of the paper

    Returns:
        Dictionary with paper metadata including Semantic Scholar ID
    """
    logger.info(f"Resolving Semantic Scholar ID for DOI: {doi}")
    try:
        paper = client.get_paper_by_id(f"DOI:{doi}")
        logger.info(f"Found Semantic Scholar ID: {paper.get('paperId')}")
        return paper
    except Exception as e:
        logger.error(f"Failed to resolve Semantic Scholar ID: {e}")
        return {}


def resolve_openalex_id(client: OpenAlexClient, doi: str) -> dict:
    """
    Resolve OpenAlex work ID from DOI.

    Args:
        client: OpenAlex API client
        doi: DOI of the paper

    Returns:
        Dictionary with work metadata including OpenAlex ID
    """
    logger.info(f"Resolving OpenAlex ID for DOI: {doi}")
    try:
        # OpenAlex expects DOI with https://doi.org/ prefix
        work = client.get_work_by_doi(f"https://doi.org/{doi}")
        openalex_id = work.get('id', '').split('/')[-1]  # Extract ID from URL
        logger.info(f"Found OpenAlex ID: {openalex_id}")
        return work
    except Exception as e:
        logger.error(f"Failed to resolve OpenAlex ID: {e}")
        return {}


def save_resolved_ids(output_path: Path, resolved_data: dict):
    """
    Save resolved IDs to JSON file.

    Args:
        output_path: Path to output JSON file
        resolved_data: Dictionary with resolved IDs and metadata
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, 'w') as f:
        json.dump(resolved_data, f, indent=2)
    logger.info(f"Saved resolved IDs to {output_path}")


def main():
    """Main entry point for ID resolution."""
    # Setup logging
    config = load_config()
    setup_logging(
        level=config['logging']['level'],
        log_to_file=config['logging']['log_to_file'],
        log_to_console=config['logging']['log_to_console']
    )

    logger.info("Starting MIMIC-III paper ID resolution")

    # Get MIMIC-III paper details from config
    mimic_paper = config['mimic_paper']
    doi = mimic_paper['doi']
    pmid = mimic_paper['pmid']

    logger.info(f"MIMIC-III DOI: {doi}")
    logger.info(f"MIMIC-III PMID: {pmid}")

    # Initialize API clients
    ss_config = config['apis']['semantic_scholar']
    ss_client = SemanticScholarClient(
        api_key=ss_config.get('api_key'),
        rate_limit=ss_config['rate_limit'],
        fields=ss_config['fields'],
        timeout=ss_config['timeout'],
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

    # Resolve IDs
    semantic_scholar_data = resolve_semantic_scholar_id(ss_client, doi)
    openalex_data = resolve_openalex_id(openalex_client, doi)

    # Extract IDs
    semantic_scholar_id = semantic_scholar_data.get('paperId')
    openalex_id = openalex_data.get('id', '').split('/')[-1] if openalex_data.get('id') else None

    # Prepare output data
    resolved_data = {
        'mimic_paper': {
            'title': mimic_paper['title'],
            'doi': doi,
            'pmid': pmid,
            'semantic_scholar_id': semantic_scholar_id,
            'openalex_id': openalex_id
        },
        'semantic_scholar': {
            'paper_id': semantic_scholar_id,
            'citation_count': semantic_scholar_data.get('citationCount'),
            'year': semantic_scholar_data.get('year'),
            'venue': semantic_scholar_data.get('venue')
        },
        'openalex': {
            'id': openalex_id,
            'cited_by_count': openalex_data.get('cited_by_count'),
            'publication_year': openalex_data.get('publication_year')
        }
    }

    # Save to file
    output_path = Path(config['paths']['interim']) / 'mimic_paper_ids.json'
    save_resolved_ids(output_path, resolved_data)

    # Print summary
    logger.info("\n" + "="*60)
    logger.info("ID Resolution Summary")
    logger.info("="*60)
    logger.info(f"DOI: {doi}")
    logger.info(f"PMID: {pmid}")
    logger.info(f"Semantic Scholar ID: {semantic_scholar_id}")
    logger.info(f"OpenAlex ID: {openalex_id}")

    if semantic_scholar_data.get('citationCount'):
        logger.info(f"\nSemantic Scholar Citation Count: {semantic_scholar_data['citationCount']}")
    if openalex_data.get('cited_by_count'):
        logger.info(f"OpenAlex Citation Count: {openalex_data['cited_by_count']}")

    logger.info("="*60)
    logger.info(f"\nResolved IDs saved to: {output_path}")

    # Check if all IDs were resolved successfully
    if not semantic_scholar_id:
        logger.warning("WARNING: Failed to resolve Semantic Scholar ID")
    if not openalex_id:
        logger.warning("WARNING: Failed to resolve OpenAlex ID")

    if semantic_scholar_id and openalex_id:
        logger.info("\nAll IDs resolved successfully!")
        return 0
    else:
        logger.error("\nFailed to resolve some IDs. Check warnings above.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
