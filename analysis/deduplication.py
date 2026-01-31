"""
Deduplication of citation data from multiple sources.

This module identifies and merges duplicate papers using exact ID matching
and fuzzy title matching, following the priority order configured in config.yaml.
"""

import json
import sys
from pathlib import Path
from typing import Dict, List, Any, Tuple, Set
from collections import defaultdict

import yaml
from fuzzywuzzy import fuzz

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
    data = []
    with open(file_path, 'r') as f:
        for line in f:
            data.append(json.loads(line.strip()))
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


def normalize_title(title: str) -> str:
    """
    Normalize title for comparison.

    Args:
        title: Paper title

    Returns:
        Normalized title
    """
    if not title:
        return ""
    # Convert to lowercase and remove extra whitespace
    return ' '.join(title.lower().split())


def build_id_lookups(papers: List[Dict[str, Any]]) -> Dict[str, Dict[str, List[int]]]:
    """
    Build lookup dictionaries for each ID type.

    Args:
        papers: List of normalized papers

    Returns:
        Dictionary of ID type -> ID value -> list of paper indices
    """
    lookups = {
        'doi': defaultdict(list),
        'pmid': defaultdict(list),
        'semantic_scholar_id': defaultdict(list),
        'openalex_id': defaultdict(list)
    }

    for idx, paper in enumerate(papers):
        external_ids = paper.get('external_ids', {})

        for id_type in lookups:
            id_value = external_ids.get(id_type)
            if id_value:
                # Normalize ID (lowercase, strip whitespace)
                id_value = str(id_value).strip().lower()
                lookups[id_type][id_value].append(idx)

    return lookups


def find_duplicates_by_id(
    papers: List[Dict[str, Any]],
    id_lookups: Dict[str, Dict[str, List[int]]],
    priority_order: List[str]
) -> Tuple[Set[Tuple[int, int]], Dict[str, int]]:
    """
    Find duplicate papers using ID matching.

    Args:
        papers: List of normalized papers
        id_lookups: ID lookup dictionaries
        priority_order: Priority order for ID matching

    Returns:
        Tuple of (set of duplicate pairs, stats dictionary)
    """
    duplicate_pairs = set()
    stats = {id_type: 0 for id_type in priority_order}

    for id_type in priority_order:
        if id_type not in id_lookups:
            continue

        for id_value, indices in id_lookups[id_type].items():
            if len(indices) > 1:
                # Found duplicates with this ID
                # Add all pairs
                for i in range(len(indices)):
                    for j in range(i + 1, len(indices)):
                        idx1, idx2 = sorted([indices[i], indices[j]])
                        if (idx1, idx2) not in duplicate_pairs:
                            duplicate_pairs.add((idx1, idx2))
                            stats[id_type] += 1

    return duplicate_pairs, stats


def find_duplicates_by_fuzzy_title(
    papers: List[Dict[str, Any]],
    threshold: float,
    review_threshold: float
) -> Tuple[Set[Tuple[int, int]], List[Tuple[int, int, float]]]:
    """
    Find duplicate papers using fuzzy title matching.

    Args:
        papers: List of normalized papers
        threshold: Minimum similarity score for automatic matching
        review_threshold: Minimum score for manual review flagging

    Returns:
        Tuple of (duplicate pairs set, review pairs list with scores)
    """
    duplicate_pairs = set()
    review_pairs = []

    # Create title -> indices mapping
    title_groups = defaultdict(list)
    for idx, paper in enumerate(papers):
        title = normalize_title(paper.get('title', ''))
        if title:
            title_groups[title].append(idx)

    # Check exact title matches first
    for title, indices in title_groups.items():
        if len(indices) > 1:
            for i in range(len(indices)):
                for j in range(i + 1, len(indices)):
                    idx1, idx2 = sorted([indices[i], indices[j]])
                    duplicate_pairs.add((idx1, idx2))

    # Fuzzy matching for different titles
    titles_to_check = list(title_groups.keys())
    logger.info(f"Performing fuzzy matching on {len(titles_to_check)} unique titles...")

    for i in range(len(titles_to_check)):
        if i % 100 == 0 and i > 0:
            logger.info(f"Processed {i}/{len(titles_to_check)} titles...")

        title1 = titles_to_check[i]
        for j in range(i + 1, len(titles_to_check)):
            title2 = titles_to_check[j]

            # Use token_sort_ratio for fuzzy matching (handles word order differences)
            similarity = fuzz.token_sort_ratio(title1, title2) / 100.0

            if similarity >= threshold:
                # High similarity - mark as duplicate
                for idx1 in title_groups[title1]:
                    for idx2 in title_groups[title2]:
                        pair = tuple(sorted([idx1, idx2]))
                        duplicate_pairs.add(pair)
            elif similarity >= review_threshold:
                # Medium similarity - flag for manual review
                for idx1 in title_groups[title1]:
                    for idx2 in title_groups[title2]:
                        pair = tuple(sorted([idx1, idx2]))
                        review_pairs.append((*pair, similarity))

    return duplicate_pairs, review_pairs


def merge_duplicate_papers(
    papers: List[Dict[str, Any]],
    duplicate_pairs: Set[Tuple[int, int]]
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    Merge duplicate papers into unique records.

    Args:
        papers: List of normalized papers
        duplicate_pairs: Set of (idx1, idx2) duplicate pairs

    Returns:
        Tuple of (deduplicated papers list, merge statistics)
    """
    # Build equivalence classes using union-find
    parent = list(range(len(papers)))

    def find(x):
        if parent[x] != x:
            parent[x] = find(parent[x])
        return parent[x]

    def union(x, y):
        px, py = find(x), find(y)
        if px != py:
            parent[px] = py

    # Union all duplicate pairs
    for idx1, idx2 in duplicate_pairs:
        union(idx1, idx2)

    # Group papers by their root parent
    groups = defaultdict(list)
    for idx in range(len(papers)):
        root = find(idx)
        groups[root].append(idx)

    # Merge papers in each group
    logger.info(f"Merging {len(duplicate_pairs)} duplicate pairs into {len(groups)} unique papers...")

    deduplicated_papers = []
    merge_stats = {
        'original_count': len(papers),
        'duplicate_groups': len([g for g in groups.values() if len(g) > 1]),
        'total_duplicates_removed': len(papers) - len(groups),
        'source_preference': defaultdict(int)
    }

    for root, indices in groups.items():
        if len(indices) == 1:
            # No duplicates, use as is
            deduplicated_papers.append(papers[indices[0]])
        else:
            # Merge multiple papers
            merged = merge_papers([papers[i] for i in indices])
            deduplicated_papers.append(merged)
            merge_stats['source_preference'][merged['source_api']] += 1

    return deduplicated_papers, merge_stats


def merge_papers(paper_group: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Merge a group of duplicate papers into one record.

    Merging strategy:
    - Prefer Semantic Scholar > OpenAlex > PubMed for field values
    - Combine all external IDs
    - Use most complete/longest values when preference is same

    Args:
        paper_group: List of duplicate papers to merge

    Returns:
        Merged paper dictionary
    """
    # Define source priority
    source_priority = {
        'semantic_scholar': 0,
        'openalex': 1,
        'pubmed': 2
    }

    # Sort by source priority
    sorted_papers = sorted(
        paper_group,
        key=lambda p: source_priority.get(p['source_api'], 99)
    )

    # Start with highest priority paper
    merged = sorted_papers[0].copy()

    # Merge external IDs from all papers
    all_external_ids = {
        'doi': None,
        'pmid': None,
        'semantic_scholar_id': None,
        'openalex_id': None
    }

    for paper in sorted_papers:
        ext_ids = paper.get('external_ids', {})
        for id_type, id_value in ext_ids.items():
            if id_value and not all_external_ids.get(id_type):
                all_external_ids[id_type] = id_value

    merged['external_ids'] = all_external_ids

    # Merge other fields - prefer non-null values
    for paper in sorted_papers:
        # Title - prefer longer
        if not merged.get('title') or (paper.get('title') and len(paper['title']) > len(merged['title'])):
            merged['title'] = paper['title']

        # Abstract - prefer non-null and longer
        if not merged.get('abstract') or (paper.get('abstract') and len(paper.get('abstract', '')) > len(merged.get('abstract', ''))):
            merged['abstract'] = paper['abstract']

        # Year - prefer non-null
        if not merged.get('year') and paper.get('year'):
            merged['year'] = paper['year']

        # Venue - prefer non-null
        if not merged.get('venue') and paper.get('venue'):
            merged['venue'] = paper['venue']

        # Citation count - prefer higher
        if paper.get('citation_count'):
            if not merged.get('citation_count') or paper['citation_count'] > merged['citation_count']:
                merged['citation_count'] = paper['citation_count']

        # Authors - prefer longer list
        if not merged.get('authors') or (paper.get('authors') and len(paper.get('authors', [])) > len(merged.get('authors', []))):
            merged['authors'] = paper['authors']

    # Keep track of which sources were merged
    merged['merged_from_sources'] = list(set(p['source_api'] for p in sorted_papers))
    merged['duplicate_count'] = len(sorted_papers)

    return merged


def calculate_dedup_statistics(
    original_count: int,
    deduplicated_count: int,
    id_match_stats: Dict[str, int],
    fuzzy_match_count: int,
    papers_by_source: Dict[str, int]
) -> Dict[str, Any]:
    """
    Calculate deduplication statistics.

    Args:
        original_count: Original number of papers
        deduplicated_count: Number after deduplication
        id_match_stats: Statistics for ID-based matching
        fuzzy_match_count: Number of fuzzy matches
        papers_by_source: Count of papers by source API

    Returns:
        Statistics dictionary
    """
    duplicates_removed = original_count - deduplicated_count
    dedup_rate = 100 * duplicates_removed / original_count if original_count > 0 else 0

    return {
        'original_count': original_count,
        'deduplicated_count': deduplicated_count,
        'duplicates_removed': duplicates_removed,
        'deduplication_rate': round(dedup_rate, 2),
        'id_matches': id_match_stats,
        'fuzzy_matches': fuzzy_match_count,
        'papers_by_source': papers_by_source
    }


def main():
    """Main entry point for deduplication."""
    # Load configuration
    config = load_config()

    # Setup logging
    setup_logging(
        level=config['logging']['level'],
        log_to_file=config['logging']['log_to_file'],
        log_to_console=config['logging']['log_to_console']
    )

    logger.info("="*60)
    logger.info("Citation Data Deduplication")
    logger.info("="*60)

    # Setup paths
    interim_path = Path(config['paths']['interim'])
    processed_path = Path(config['paths']['processed'])

    # Load normalized data
    input_path = interim_path / 'normalized_citations.jsonl'
    logger.info(f"\nLoading normalized data from {input_path}")
    papers = load_jsonl(input_path)
    logger.info(f"Loaded {len(papers)} papers")

    # Get deduplication config
    dedup_config = config['deduplication']
    fuzzy_threshold = dedup_config['fuzzy_title_threshold']
    review_threshold = dedup_config['title_similarity_review_threshold']
    priority_order = dedup_config['match_priority']

    # Build ID lookups
    logger.info("\nBuilding ID lookup tables...")
    id_lookups = build_id_lookups(papers)

    # Log ID coverage
    logger.info("\nID Coverage:")
    for id_type, lookup in id_lookups.items():
        coverage = len(lookup)
        logger.info(f"  {id_type}: {coverage} unique IDs")

    # Find duplicates by ID
    logger.info("\nFinding duplicates by ID matching...")
    id_duplicates, id_match_stats = find_duplicates_by_id(papers, id_lookups, priority_order)
    logger.info(f"Found {len(id_duplicates)} duplicate pairs by ID matching")

    for id_type, count in id_match_stats.items():
        if count > 0:
            logger.info(f"  {id_type}: {count} matches")

    # Find duplicates by fuzzy title matching
    logger.info(f"\nFinding duplicates by fuzzy title matching (threshold: {fuzzy_threshold})...")
    title_duplicates, review_pairs = find_duplicates_by_fuzzy_title(
        papers, fuzzy_threshold, review_threshold
    )

    # Combine all duplicates (union of ID and title matches)
    all_duplicates = id_duplicates.union(title_duplicates)
    fuzzy_only = len(title_duplicates) - len(title_duplicates.intersection(id_duplicates))

    logger.info(f"Found {len(title_duplicates)} duplicate pairs by fuzzy title matching")
    logger.info(f"  ({fuzzy_only} new pairs not found by ID matching)")
    logger.info(f"Total unique duplicate pairs: {len(all_duplicates)}")

    if review_pairs:
        logger.info(f"\nFound {len(review_pairs)} pairs for manual review (similarity {review_threshold}-{fuzzy_threshold})")

    # Merge duplicates
    logger.info("\nMerging duplicate papers...")
    deduplicated_papers, merge_stats = merge_duplicate_papers(papers, all_duplicates)

    logger.info(f"Deduplicated to {len(deduplicated_papers)} unique papers")
    logger.info(f"Removed {merge_stats['total_duplicates_removed']} duplicates")

    # Save deduplicated data
    output_path = processed_path / 'deduplicated_citations.jsonl'
    save_jsonl(output_path, deduplicated_papers)
    logger.info(f"\nSaved deduplicated papers to {output_path}")

    # Calculate and save statistics
    papers_by_source = defaultdict(int)
    for paper in papers:
        papers_by_source[paper['source_api']] += 1

    stats = calculate_dedup_statistics(
        original_count=len(papers),
        deduplicated_count=len(deduplicated_papers),
        id_match_stats=id_match_stats,
        fuzzy_match_count=fuzzy_only,
        papers_by_source=dict(papers_by_source)
    )

    # Add merge stats
    stats['merge_statistics'] = merge_stats

    # Save review pairs if any
    if review_pairs:
        review_path = processed_path / 'manual_review_pairs.json'
        review_data = [
            {
                'paper1_idx': idx1,
                'paper1_title': papers[idx1]['title'],
                'paper2_idx': idx2,
                'paper2_title': papers[idx2]['title'],
                'similarity': round(sim, 2)
            }
            for idx1, idx2, sim in review_pairs[:100]  # Save top 100 for review
        ]
        with open(review_path, 'w') as f:
            json.dump(review_data, f, indent=2)
        logger.info(f"Saved {len(review_data)} pairs for manual review to {review_path}")

    stats_path = processed_path / 'deduplication_stats.json'
    with open(stats_path, 'w') as f:
        json.dump(stats, f, indent=2)

    # Print summary
    logger.info("\n" + "="*60)
    logger.info("Deduplication Summary")
    logger.info("="*60)
    logger.info(f"Original papers: {stats['original_count']}")
    logger.info(f"Deduplicated papers: {stats['deduplicated_count']}")
    logger.info(f"Duplicates removed: {stats['duplicates_removed']}")
    logger.info(f"Deduplication rate: {stats['deduplication_rate']}%")

    logger.info("\nDuplicates found by method:")
    for id_type, count in id_match_stats.items():
        if count > 0:
            logger.info(f"  {id_type}: {count}")
    logger.info(f"  fuzzy_title (new): {fuzzy_only}")

    logger.info("\nOriginal papers by source:")
    for source, count in papers_by_source.items():
        logger.info(f"  {source}: {count}")

    logger.info("="*60)
    logger.info(f"Statistics saved to: {stats_path}")
    logger.info("="*60)

    return 0


if __name__ == "__main__":
    sys.exit(main())
