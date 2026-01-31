"""
API client implementations for citation data collection.

This module provides client classes for Semantic Scholar, PubMed, and OpenAlex APIs
with built-in rate limiting, caching, retry logic, and error handling.
"""

import time
import random
from typing import Dict, List, Optional, Any
from abc import ABC, abstractmethod

import requests
from ratelimit import limits, sleep_and_retry

from .cache_manager import APICache
from .logging_config import get_logger

logger = get_logger(__name__)


class BaseAPIClient(ABC):
    """Base class for API clients with common functionality."""

    def __init__(
        self,
        api_name: str,
        base_url: str,
        rate_limit: int,
        cache_expire_days: int = 30,
        timeout: int = 30,
        max_retries: int = 3,
        backoff_factor: float = 2.0
    ):
        """
        Initialize the API client.

        Args:
            api_name: Name of the API
            base_url: Base URL for API endpoints
            rate_limit: Maximum requests per second
            cache_expire_days: Cache expiration in days
            timeout: Request timeout in seconds
            max_retries: Maximum number of retry attempts
            backoff_factor: Exponential backoff multiplier
        """
        self.api_name = api_name
        self.base_url = base_url.rstrip('/')
        self.rate_limit = rate_limit
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff_factor = backoff_factor

        # Initialize cache
        self.cache = APICache(api_name, expire_days=cache_expire_days)

        logger.info(f"Initialized {api_name} client with rate limit: {rate_limit} req/s")

    @abstractmethod
    def get_citing_papers(self, *args, **kwargs) -> List[Dict[str, Any]]:
        """
        Get papers citing a reference paper.

        Must be implemented by subclasses.
        """
        pass

    def _make_request(
        self,
        method: str,
        url: str,
        params: Optional[Dict] = None,
        headers: Optional[Dict] = None,
        json_data: Optional[Dict] = None
    ) -> requests.Response:
        """
        Make an HTTP request with retry logic and error handling.

        Args:
            method: HTTP method ('GET' or 'POST')
            url: Request URL
            params: Query parameters
            headers: Request headers
            json_data: JSON payload for POST requests

        Returns:
            Response object

        Raises:
            requests.exceptions.RequestException: If request fails after all retries
        """
        for attempt in range(self.max_retries):
            try:
                if method.upper() == 'GET':
                    response = self.cache.get(
                        url,
                        params=params,
                        headers=headers,
                        timeout=self.timeout
                    )
                elif method.upper() == 'POST':
                    response = self.cache.post(
                        url,
                        params=params,
                        headers=headers,
                        json=json_data,
                        timeout=self.timeout
                    )
                else:
                    raise ValueError(f"Unsupported HTTP method: {method}")

                # Check for rate limiting
                if response.status_code == 429:
                    retry_after = int(response.headers.get('Retry-After', 60))
                    logger.warning(f"Rate limited. Waiting {retry_after}s before retry...")
                    time.sleep(retry_after)
                    continue

                # Raise for other HTTP errors
                response.raise_for_status()
                return response

            except requests.exceptions.Timeout:
                logger.warning(f"Request timeout (attempt {attempt + 1}/{self.max_retries})")
                if attempt < self.max_retries - 1:
                    wait_time = self._calculate_backoff(attempt)
                    time.sleep(wait_time)
                else:
                    raise

            except requests.exceptions.RequestException as e:
                logger.warning(f"Request failed: {e} (attempt {attempt + 1}/{self.max_retries})")
                if attempt < self.max_retries - 1:
                    wait_time = self._calculate_backoff(attempt)
                    time.sleep(wait_time)
                else:
                    raise

        raise requests.exceptions.RequestException(f"Failed after {self.max_retries} retries")

    def _calculate_backoff(self, attempt: int) -> float:
        """
        Calculate exponential backoff with jitter.

        Args:
            attempt: Current attempt number (0-indexed)

        Returns:
            Wait time in seconds
        """
        backoff = self.backoff_factor ** attempt
        jitter = random.uniform(0, 0.1 * backoff)
        return backoff + jitter


class SemanticScholarClient(BaseAPIClient):
    """Client for Semantic Scholar API."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        rate_limit: int = 100,
        fields: Optional[List[str]] = None,
        **kwargs
    ):
        """
        Initialize Semantic Scholar client.

        Args:
            api_key: Optional API key for higher rate limits
            rate_limit: Requests per second (100 without key, 1000 with key)
            fields: Fields to retrieve for each paper
            **kwargs: Additional arguments for BaseAPIClient
        """
        super().__init__(
            api_name="semantic_scholar",
            base_url="https://api.semanticscholar.org/graph/v1",
            rate_limit=rate_limit,
            **kwargs
        )

        self.api_key = api_key
        self.fields = fields or [
            "paperId", "title", "abstract", "year", "authors",
            "citationCount", "venue", "fieldsOfStudy", "externalIds"
        ]

        # Set up rate limiting decorator
        self._rate_limited_request = sleep_and_retry(
            limits(calls=rate_limit, period=1)(self._make_request)
        )

    def get_paper_by_id(self, paper_id: str) -> Dict[str, Any]:
        """
        Get paper details by Semantic Scholar ID or external ID.

        Args:
            paper_id: Semantic Scholar paper ID, DOI, PMID, etc.

        Returns:
            Paper metadata dictionary
        """
        url = f"{self.base_url}/paper/{paper_id}"
        params = {"fields": ",".join(self.fields)}
        headers = {"x-api-key": self.api_key} if self.api_key else {}

        response = self._rate_limited_request("GET", url, params=params, headers=headers)
        return response.json()

    def get_citing_papers(
        self,
        paper_id: str,
        limit: int = 1000,
        offset: int = 0
    ) -> List[Dict[str, Any]]:
        """
        Get papers citing a specific paper.

        Args:
            paper_id: Semantic Scholar paper ID or external ID
            limit: Maximum number of citations to retrieve per request
            offset: Offset for pagination

        Returns:
            List of citing paper metadata
        """
        url = f"{self.base_url}/paper/{paper_id}/citations"
        params = {
            "fields": ",".join(self.fields),
            "limit": min(limit, 1000),  # API max is 1000
            "offset": offset
        }
        headers = {"x-api-key": self.api_key} if self.api_key else {}

        response = self._rate_limited_request("GET", url, params=params, headers=headers)
        data = response.json()

        # Extract citing papers from response
        citations = data.get("data", [])
        return [item.get("citingPaper", {}) for item in citations]

    def get_all_citing_papers(self, paper_id: str) -> List[Dict[str, Any]]:
        """
        Get all papers citing a specific paper (handles pagination).

        Args:
            paper_id: Semantic Scholar paper ID or external ID

        Returns:
            List of all citing papers
        """
        all_papers = []
        offset = 0
        limit = 1000

        logger.info(f"Fetching all citations for paper {paper_id}")

        while True:
            papers = self.get_citing_papers(paper_id, limit=limit, offset=offset)

            if not papers:
                break

            all_papers.extend(papers)
            logger.info(f"Retrieved {len(all_papers)} citations so far...")

            if len(papers) < limit:
                # Last page
                break

            offset += limit

        logger.info(f"Total citations retrieved: {len(all_papers)}")
        return all_papers


class PubMedClient(BaseAPIClient):
    """Client for PubMed/Entrez API."""

    def __init__(
        self,
        email: str,
        api_key: Optional[str] = None,
        rate_limit: int = 3,
        tool: str = "mimic_citation_analysis",
        **kwargs
    ):
        """
        Initialize PubMed client.

        Args:
            email: Email address (required by NCBI)
            api_key: Optional API key for higher rate limits
            rate_limit: Requests per second (3 without key, 10 with key)
            tool: Tool name for identification
            **kwargs: Additional arguments for BaseAPIClient
        """
        super().__init__(
            api_name="pubmed",
            base_url="https://eutils.ncbi.nlm.nih.gov/entrez/eutils",
            rate_limit=rate_limit,
            **kwargs
        )

        self.email = email
        self.api_key = api_key
        self.tool = tool

        # Set up rate limiting
        self._rate_limited_request = sleep_and_retry(
            limits(calls=rate_limit, period=1)(self._make_request)
        )

    def _get_base_params(self) -> Dict[str, str]:
        """Get base parameters required for all requests."""
        params = {
            "email": self.email,
            "tool": self.tool
        }
        if self.api_key:
            params["api_key"] = self.api_key
        return params

    def search(self, query: str, retmax: int = 10000) -> List[str]:
        """
        Search PubMed for papers matching a query.

        Args:
            query: PubMed search query
            retmax: Maximum number of results to return

        Returns:
            List of PMIDs
        """
        url = f"{self.base_url}/esearch.fcgi"
        params = self._get_base_params()
        params.update({
            "db": "pubmed",
            "term": query,
            "retmax": retmax,
            "retmode": "json"
        })

        response = self._rate_limited_request("GET", url, params=params)
        data = response.json()

        pmids = data.get("esearchresult", {}).get("idlist", [])
        logger.info(f"Found {len(pmids)} PMIDs for query: {query}")
        return pmids

    def fetch_details(self, pmids: List[str], batch_size: int = 200) -> List[Dict[str, Any]]:
        """
        Fetch detailed information for PMIDs.

        Args:
            pmids: List of PubMed IDs
            batch_size: Number of PMIDs to fetch per request (max 200)

        Returns:
            List of paper metadata dictionaries
        """
        import xml.etree.ElementTree as ET

        all_papers = []

        for i in range(0, len(pmids), batch_size):
            batch = pmids[i:i + batch_size]

            url = f"{self.base_url}/efetch.fcgi"
            params = self._get_base_params()
            params.update({
                "db": "pubmed",
                "id": ",".join(batch),
                "rettype": "abstract",
                "retmode": "xml"
            })

            response = self._rate_limited_request("GET", url, params=params)

            # Parse XML response
            try:
                root = ET.fromstring(response.content)
                articles = root.findall(".//PubmedArticle")

                for article in articles:
                    paper = self._parse_pubmed_article(article)
                    all_papers.append(paper)

                logger.info(f"Fetched details for {len(articles)} papers (batch {i // batch_size + 1})")

            except ET.ParseError as e:
                logger.error(f"Failed to parse XML response: {e}")

        return all_papers

    def _parse_pubmed_article(self, article) -> Dict[str, Any]:
        """Parse a PubMed article XML element."""
        import xml.etree.ElementTree as ET

        # Extract PMID
        pmid_elem = article.find(".//PMID")
        pmid = pmid_elem.text if pmid_elem is not None else None

        # Extract title
        title_elem = article.find(".//ArticleTitle")
        title = title_elem.text if title_elem is not None else None

        # Extract abstract
        abstract_texts = article.findall(".//AbstractText")
        abstract = " ".join([elem.text for elem in abstract_texts if elem.text]) if abstract_texts else None

        # Extract year
        year_elem = article.find(".//PubDate/Year")
        year = int(year_elem.text) if year_elem is not None and year_elem.text else None

        # Extract journal
        journal_elem = article.find(".//Journal/Title")
        journal = journal_elem.text if journal_elem is not None else None

        # Extract MeSH terms
        mesh_terms = []
        mesh_headings = article.findall(".//MeshHeading/DescriptorName")
        for mesh in mesh_headings:
            if mesh.text:
                mesh_terms.append(mesh.text)

        # Extract authors
        authors = []
        author_list = article.findall(".//Author")
        for author in author_list:
            last_name = author.find("LastName")
            fore_name = author.find("ForeName")
            if last_name is not None and fore_name is not None:
                authors.append(f"{fore_name.text} {last_name.text}")

        return {
            "pmid": pmid,
            "title": title,
            "abstract": abstract,
            "year": year,
            "venue": journal,
            "authors": authors,
            "mesh_terms": mesh_terms
        }

    def get_citing_papers(self, pmid: str) -> List[Dict[str, Any]]:
        """
        Get papers citing a specific PMID.

        Note: This uses text search as PubMed doesn't have a direct citation API.

        Args:
            pmid: PubMed ID

        Returns:
            List of citing papers
        """
        # Search for papers that mention MIMIC-III in text
        query = '("MIMIC-III" OR "MIMIC III") AND (database OR dataset)'
        pmids = self.search(query)
        papers = self.fetch_details(pmids)
        return papers


class OpenAlexClient(BaseAPIClient):
    """Client for OpenAlex API."""

    def __init__(
        self,
        email: str,
        rate_limit: int = 10,
        per_page: int = 200,
        **kwargs
    ):
        """
        Initialize OpenAlex client.

        Args:
            email: Email for polite pool access
            rate_limit: Requests per second
            per_page: Results per page (max 200)
            **kwargs: Additional arguments for BaseAPIClient
        """
        super().__init__(
            api_name="openalex",
            base_url="https://api.openalex.org",
            rate_limit=rate_limit,
            **kwargs
        )

        self.email = email
        self.per_page = min(per_page, 200)

        # Set up rate limiting
        self._rate_limited_request = sleep_and_retry(
            limits(calls=rate_limit, period=1)(self._make_request)
        )

    def _get_headers(self) -> Dict[str, str]:
        """Get headers for polite pool access."""
        return {
            "User-Agent": f"mailto:{self.email}",
            "Accept": "application/json"
        }

    def get_work_by_doi(self, doi: str) -> Dict[str, Any]:
        """
        Get work details by DOI.

        Args:
            doi: DOI of the work

        Returns:
            Work metadata dictionary
        """
        url = f"{self.base_url}/works/{doi}"
        response = self._rate_limited_request("GET", url, headers=self._get_headers())
        return response.json()

    def get_citing_works(
        self,
        openalex_id: str,
        cursor: str = "*",
        per_page: int = None
    ) -> Dict[str, Any]:
        """
        Get works citing a specific work.

        Args:
            openalex_id: OpenAlex work ID (e.g., W2023271753)
            cursor: Pagination cursor
            per_page: Results per page

        Returns:
            Dictionary with citing works and next cursor
        """
        per_page = per_page or self.per_page

        url = f"{self.base_url}/works"
        params = {
            "filter": f"cites:{openalex_id}",
            "per-page": per_page,
            "cursor": cursor
        }

        response = self._rate_limited_request("GET", url, params=params, headers=self._get_headers())
        data = response.json()

        return {
            "works": data.get("results", []),
            "next_cursor": data.get("meta", {}).get("next_cursor"),
            "count": data.get("meta", {}).get("count", 0)
        }

    def get_all_citing_works(self, openalex_id: str) -> List[Dict[str, Any]]:
        """
        Get all works citing a specific work (handles pagination).

        Args:
            openalex_id: OpenAlex work ID

        Returns:
            List of all citing works
        """
        all_works = []
        cursor = "*"

        logger.info(f"Fetching all citations for work {openalex_id}")

        while cursor:
            result = self.get_citing_works(openalex_id, cursor=cursor)
            works = result["works"]
            all_works.extend(works)

            logger.info(f"Retrieved {len(all_works)} citations so far...")

            cursor = result["next_cursor"]

        logger.info(f"Total citations retrieved: {len(all_works)}")
        return all_works


if __name__ == "__main__":
    # Example usage
    from logging_config import setup_logging

    setup_logging(level="DEBUG")

    # Test Semantic Scholar client
    ss_client = SemanticScholarClient()
    # paper = ss_client.get_paper_by_id("DOI:10.1038/sdata.2016.35")
    # print(f"Paper: {paper.get('title')}")

    # Test PubMed client
    pm_client = PubMedClient(email="test@example.com")
    # results = pm_client.search("MIMIC-III")
    # print(f"Found {len(results)} results")

    # Test OpenAlex client
    oa_client = OpenAlexClient(email="test@example.com")
    # work = oa_client.get_work_by_doi("10.1038/sdata.2016.35")
    # print(f"Work: {work.get('title')}")

    print("API clients initialized successfully!")
