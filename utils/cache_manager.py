"""
Cache manager for API responses.

This module provides caching utilities using requests-cache to avoid
re-fetching data from APIs and to respect rate limits.
"""

import os
from pathlib import Path
from datetime import timedelta
from typing import Optional

import requests_cache
from requests_cache import CachedSession

from .logging_config import get_logger

logger = get_logger(__name__)


class CacheManager:
    """Manager for HTTP request caching."""

    def __init__(
        self,
        cache_dir: str = "./data/cache",
        cache_name: str = "api_cache",
        expire_after: int = 30,  # days
        backend: str = "sqlite"
    ):
        """
        Initialize the cache manager.

        Args:
            cache_dir: Directory to store cache files
            cache_name: Name of the cache database
            expire_after: Cache expiration time in days
            backend: Cache backend ('sqlite', 'memory', 'filesystem', 'mongodb', 'redis')
        """
        self.cache_dir = Path(cache_dir)
        self.cache_name = cache_name
        self.expire_after = timedelta(days=expire_after)
        self.backend = backend

        # Create cache directory
        self.cache_dir.mkdir(parents=True, exist_ok=True)

        # Full path to cache database
        self.cache_path = self.cache_dir / cache_name

        logger.info(f"Initializing cache at {self.cache_path} with {expire_after} day expiration")

    def get_session(
        self,
        expire_after: Optional[int] = None,
        allowable_methods: tuple = ('GET', 'POST'),
        allowable_codes: tuple = (200,)
    ) -> CachedSession:
        """
        Get a cached session for making HTTP requests.

        Args:
            expire_after: Override default expiration time (in days)
            allowable_methods: HTTP methods to cache
            allowable_codes: HTTP status codes to cache

        Returns:
            CachedSession instance
        """
        expiration = timedelta(days=expire_after) if expire_after else self.expire_after

        session = requests_cache.CachedSession(
            cache_name=str(self.cache_path),
            backend=self.backend,
            expire_after=expiration,
            allowable_methods=allowable_methods,
            allowable_codes=allowable_codes,
            # Store cache metadata in headers
            include_get_headers=True,
            # Match requests on both URL and headers
            match_headers=False,
        )

        logger.debug(f"Created cached session with {expiration} expiration")
        return session

    def clear_cache(self):
        """Clear all cached responses."""
        session = self.get_session()
        session.cache.clear()
        logger.info("Cleared all cached responses")

    def get_cache_info(self) -> dict:
        """
        Get information about the cache.

        Returns:
            Dictionary with cache statistics
        """
        session = self.get_session()

        # Get cache size
        cache_file = Path(f"{self.cache_path}.sqlite")
        cache_size_mb = cache_file.stat().st_size / (1024 * 1024) if cache_file.exists() else 0

        # Get number of cached responses
        num_responses = len(session.cache.responses)

        info = {
            "cache_path": str(self.cache_path),
            "backend": self.backend,
            "expire_after_days": self.expire_after.days,
            "cache_size_mb": round(cache_size_mb, 2),
            "num_cached_responses": num_responses,
        }

        logger.debug(f"Cache info: {info}")
        return info

    def delete_expired(self):
        """Delete expired cache entries."""
        session = self.get_session()
        session.cache.delete(expired=True)
        logger.info("Deleted expired cache entries")

    def delete_by_url_pattern(self, pattern: str):
        """
        Delete cache entries matching a URL pattern.

        Args:
            pattern: URL pattern to match (substring)
        """
        session = self.get_session()

        # Get all URLs in cache
        urls_to_delete = [
            url for url in session.cache.urls()
            if pattern in url
        ]

        for url in urls_to_delete:
            session.cache.delete(urls=[url])

        logger.info(f"Deleted {len(urls_to_delete)} cache entries matching pattern: {pattern}")


class APICache:
    """
    Simplified interface for API-specific caching.

    This is a wrapper around CacheManager for easier use in API clients.
    """

    def __init__(self, api_name: str, cache_dir: str = "./data/cache", expire_days: int = 30):
        """
        Initialize API-specific cache.

        Args:
            api_name: Name of the API (used for cache naming)
            cache_dir: Directory to store cache files
            expire_days: Cache expiration in days
        """
        self.api_name = api_name
        self.manager = CacheManager(
            cache_dir=cache_dir,
            cache_name=f"{api_name}_cache",
            expire_after=expire_days
        )
        self.session = self.manager.get_session()

    def get(self, url: str, **kwargs) -> requests_cache.models.Response:
        """
        Make a cached GET request.

        Args:
            url: URL to fetch
            **kwargs: Additional arguments to pass to requests.get()

        Returns:
            Response object
        """
        response = self.session.get(url, **kwargs)

        # Log cache status
        if hasattr(response, 'from_cache') and response.from_cache:
            logger.debug(f"Cache HIT: {url}")
        else:
            logger.debug(f"Cache MISS: {url}")

        return response

    def post(self, url: str, **kwargs) -> requests_cache.models.Response:
        """
        Make a cached POST request.

        Args:
            url: URL to post to
            **kwargs: Additional arguments to pass to requests.post()

        Returns:
            Response object
        """
        response = self.session.post(url, **kwargs)

        # Log cache status
        if hasattr(response, 'from_cache') and response.from_cache:
            logger.debug(f"Cache HIT: {url}")
        else:
            logger.debug(f"Cache MISS: {url}")

        return response

    def clear(self):
        """Clear this API's cache."""
        self.manager.clear_cache()

    def info(self) -> dict:
        """Get cache information."""
        return self.manager.get_cache_info()


if __name__ == "__main__":
    # Example usage
    from logging_config import setup_logging

    setup_logging(level="DEBUG")

    # Create cache manager
    cache = CacheManager(cache_dir="./test_cache", expire_after=7)

    # Get cache info
    print(cache.get_cache_info())

    # Create API-specific cache
    api_cache = APICache("semantic_scholar", expire_days=30)

    # Make cached request (example)
    # response = api_cache.get("https://api.semanticscholar.org/v1/paper/649def34f8be52c8b66281af98ae884c09aef38b")

    print(api_cache.info())
