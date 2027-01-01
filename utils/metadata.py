"""
Telegram Bot Utility: Metadata Module
=====================================
Async clients for TMDB, TVDB, and Kitsu API enrichment with aiohttp.
"""

import aiohttp
import asyncio
from typing import Optional, Dict, Any, List
from datetime import datetime

# API Base URLs
TMDB_BASE_URL = "https://api.themoviedb.org/3"
TMDB_IMAGE_BASE = "https://image.tmdb.org/t/p"
KITSU_BASE_URL = "https://kitsu.io/api/edge"


class TMDBClient:
    """Async TMDB API client for Movies & TV series metadata."""
    
    def __init__(self, api_key: str | None = None):
        self.api_key = api_key
        self.session: Optional[aiohttp.ClientSession] = None
        self._base_url = TMDB_BASE_URL
        self._image_base = TMDB_IMAGE_BASE
    
    async def _get_session(self) -> aiohttp.ClientSession:
        """Lazy session initialization."""
        if self.session is None or self.session.closed:
            timeout = aiohttp.ClientTimeout(total=30)
            self.session = aiohttp.ClientSession(timeout=timeout)
        return self.session
    
    async def close(self):
        """Close the HTTP session."""
        if self.session and not self.session.closed:
            await self.session.close()
    
    async def _request(self, endpoint: str, params: dict = None) -> Optional[dict]:
        """Make an authenticated TMDB API request."""
        if not self.api_key:
            return None
        
        session = await self._get_session()
        url = f"{self._base_url}/{endpoint}"
        params = params or {}
        params["api_key"] = self.api_key
        params["language"] = "en-US"
        
        try:
            async with session.get(url, params=params) as response:
                if response.status == 200:
                    return await response.json()
                elif response.status == 429:  # Rate limited
                    retry_after = int(response.headers.get("Retry-After", "5"))
                    await asyncio.sleep(retry_after)
                    return None
                else:
                    return None
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            # Log but don't crash - metadata is optional
            return None
    
    async def search_movie(self, query: str) -> Optional[Dict[str, Any]]:
        """Search for a movie by query title."""
        session = await self._get_session()
        params = {"query": query}
        data = await self._request("search/movie", params)
        
        if data and data.get("results"):
            # Return the best match (first result with highest vote count or most recent)
            results = data["results"]
            # Sort by vote average descending, then by release date
            best = max(results, key=lambda x: x.get("vote_average", 0) or 0)
            return best
        return None
    
    async def get_movie_by_id(self, tmdb_id: int) -> Optional[Dict[str, Any]]:
        """Get movie details by TMDB ID."""
        data = await self._request(f"movie/{tmdb_id}")
        
        if data:
            # Enrich with external IDs for IMDb
            external_data = await self._request(f"movie/{tmdb_id}/external_ids")
            if external_data and external_data.get("imdb_id"):
                data["imdb_id"] = external_data["imdb_id"]
            
            # Build full poster URL
            if data.get("poster_path"):
                data["poster_url"] = f"{self._image_base}/w500{data['poster_path']}"
            else:
                data["poster_url"] = None
            
            # Build backdrop URL
            if data.get("backdrop_path"):
                data["backdrop_url"] = f"{self._image_base}/original{data['backdrop_path']}"
            else:
                data["backdrop_url"] = None
        
        return data
    
    async def search_tv_series(self, query: str) -> Optional[Dict[str, Any]]:
        """Search for a TV series by query title."""
        session = await self._get_session()
        params = {"query": query}
        data = await self._request("search/tv", params)
        
        if data and data.get("results"):
            results = data["results"]
            # Return best match - first with highest vote average
            best = max(results, key=lambda x: x.get("vote_average", 0) or 0)
            return best
        return None
    
    async def get_tv_series_by_id(self, tvdb_id: int) -> Optional[Dict[str, Any]]:
        """Get TV series details by TMDB TV series ID."""
        data = await self._request(f"tv/{tvdb_id}")
        
        if data:
            # Build poster URL
            if data.get("poster_path"):
                data["poster_url"] = f"{self._image_base}/w500{data['poster_path']}"
            else:
                data["poster_url"] = None
        
        return data
    
    async def get_episode_details(
        self, 
        tvdb_id: int, 
        season: int, 
        episode: int
    ) -> Optional[Dict[str, Any]]:
        """Get TV episode details."""
        data = await self._request(f"tv/{tvdb_id}/season/{season}/episode/{episode}")
        return data
    
    async def get_series_season(
        self, 
        tvdb_id: int, 
        season_number: int
    ) -> Optional[Dict[str, Any]]:
        """Get TV series season details."""
        data = await self._request(f"tv/{tvdb_id}/season/{season_number}")
        return data


class KitsuClient:
    """Public Kitsu API client - no auth needed for search operations."""
    
    def __init__(self):
        self.base_url = KITSU_BASE_URL
        self.session: Optional[aiohttp.ClientSession] = None
    
    async def _get_session(self) -> aiohttp.ClientSession:
        """Lazy session initialization."""
        if self.session is None or self.session.closed:
            timeout = aiohttp.ClientTimeout(total=30)
            self.session = aiohttp.ClientSession(timeout=timeout)
        return self.session
    
    async def close(self):
        """Close the HTTP session."""
        if self.session and not self.session.closed:
            await self.session.close()
    
    async def _request(self, endpoint: str, params: dict = None) -> Optional[dict]:
        """Make Kitsu API request (public, no auth required)."""
        session = await self._get_session()
        url = f"{self.base_url}/{endpoint}"
        params = params or {}
        
        try:
            async with session.get(url, params=params) as response:
                if response.status == 200:
                    return await response.json()
                elif response.status == 429:
                    retry_after = int(response.headers.get("Retry-After", "5"))
                    await asyncio.sleep(retry_after)
                    return None
                else:
                    return None
        except (aiohttp.ClientError, asyncio.TimeoutError):
            return None
    
    async def search_anime(self, query: str) -> Optional[Dict[str, Any]]:
        """Search for anime by query on Kitsu."""
        params = {"filter[search]": query, "page[limit]": 10}
        data = await self._request("anime", params)
        
        if data and data.get("data"):
            # Return first result or best match
            anime_data = data["data"][0]  # First result
            attributes = anime_data.get("attributes", {})
            
            return {
                "id": anime_data["id"],
                "title": attributes.get(" canonicalTitle", attributes.get("title", "Unknown")),
                "english_title": attributes.get("englishTitle"),
                "japanese_title": attributes.get("japaneseTitle"),
                "synopsis": attributes.get("synopsis"),
                "year": attributes.get("startDate", "").split("-")[0] if attributes.get("startDate") else None,
                "episode_count": attributes.get("episodeCount"),
                "rating": attributes.get("rating"),
                "status": attributes.get("status"),
                "poster_url": None,
            }
        
        return None
    
    async def search_by_anime_id(self, anime_id: int) -> Optional[Dict[str, Any]]:
        """Get anime details by Kitsu ID."""
        data = await self._request(f"anime/{anime_id}")
        
        if data:
            attributes = data.get("attributes", {})
            return {
                "id": data["id"],
                "title": attributes.get("canonicalTitle", "Unknown"),
                "english_title": attributes.get("englishTitle"),
                "japanese_title": attributes.get("japaneseTitle"),
                "synopsis": attributes.get("synopsis"),
                "year": attributes.get("startDate", "").split("-")[0] if attributes.get("startDate") else None,
                "episode_count": attributes.get("episodeCount"),
                "rating": attributes.get("rating"),
                "status": attributes.get("status"),
            }
        
        return None
    
    async def search_season(self, anime_id: int, season_number: int) -> Optional[Dict[str, Any]]:
        """Search for a specific season of an anime."""
        params = {"filter[episode]": str(season_number), "page[limit]": 5}
        data = await self._request(f"anime/{anime_id}/seasons", params)
        return data


class TVDBClient:
    """TVDB API client (optional - requires API key)."""
    
    def __init__(self, api_key: str | None = None):
        self.api_key = api_key
        self.session: Optional[aiohttp.ClientSession] = None
        self.auth_token: Optional[str] = None
    
    async def close(self):
        """Close the HTTP session."""
        if self.session and not self.session.closed:
            await self.session.close()
    
    async def _get_session(self) -> aiohttp.ClientSession:
        """Lazy session initialization."""
        if self.session is None or self.session.clowed:
            timeout = aiohttp.ClientTimeout(total=30)
            self.session = aiohttp.ClientSession(timeout=timeout)
        return self.session
    
    async def _authenticate(self) -> Optional[str]:
        """Get TVDB authentication token."""
        if self.auth_token:
            return self.auth_token
        
        if not self.api_key:
            return None
        
        session = await self._get_session()
        try:
            async with session.get(
                "https://api.thetvdb.com/login",
                params={"apikey": self.api_key}
            ) as response:
                if response.status == 200:
                    data = await response.json()
                    self.auth_token = data.get("token")
                    return self.auth_token
        except Exception:
            pass
        return None
    
    async def search_series(self, query: str) -> Optional[Dict[str, Any]]:
        """Search for TV series on TVDB."""
        auth = await self._authenticate()
        if not auth:
            return None
        
        session = await self._get_session()
        headers = {"Authorization": f"Bearer {auth}"}
        
        try:
            async with session.get(
                "https://api.thetvdb.com/search/series",
                headers=headers,
                params={"query": query}
            ) as response:
                if response.status == 200:
                    data = await response.json()
                    if data.get("data"):
                        return data["data"][0]
        except Exception:
            pass
        return None


# ── Unified Metadata Enrichment ────────────────────────────────────────────────

async def enrich_movie_metadata(
    tmdb_client: TMDBClient,
    query: str
) -> Dict[str, Any]:
    """
    Enrich movie metadata from TMDB.
    
    Returns dict with: title, year, imdb_id, rating, genres, etc.
    """
    result = {
        "title": query,
        "year": None,
        "imdb_id": None,
        "rating": None,
        "genres": [],
        "tmdb_url": None,
    }
    
    # Search TMDB
    movie_data = await tmdb_client.search_movie(query)
    if not movie_data:
        return result
    
    # Get full details
    details = await tmdb_client.get_movie_by_id(movie_data["id"])
    if not details:
        return result
    
    # Basic info
    result["title"] = details.get("title", query)
    result["year"] = details.get("release_date", "")[:4] if details.get("release_date") else None
    result["rating"] = details.get("vote_average")
    result["genres"] = [g["name"] for g in details.get("genres", [])]
    
    # IMDb ID
    imdb_id = details.get("imdb_id")
    if not imdb_id and details.get("external_ids"):
        imdb_id = details["external_ids"].get("imdb_id")
    result["imdb_id"] = imdb_id
    
    # TMDB URL
    if details.get("id"):
        result["tmdb_url"] = f"https://www.themoviedb.org/movie/{details['id']}"
    
    return result


async def enrich_tv_series_metadata(
    tmdb_client: TMDBClient,
    query: str
) -> Dict[str, Any]:
    """
    Enrich TV series metadata from TMDB.
    
    Returns dict with: title, year, status, genres, etc.
    """
    result = {
        "title": query,
        "year": None,
        "status": None,
        "genres": [],
        "tmdb_url": None,
    }
    
    # Search TMDB
    series_data = await tmdb_client.search_tv_series(query)
    if not series_data:
        return result
    
    # Get full details
    details = await tmdb_client.get_tv_series_by_id(series_data["id"])
    if not details:
        return result
    
    # Basic info
    result["title"] = details.get("name", query)
    result["year"] = details.get("first_air_date", "")[:4] if details.get("first_air_date") else None
    result["status"] = details.get("status")
    result["genres"] = [g["name"] for g in details.get("genres", [])]
    
    # TMDB URL
    if details.get("id"):
        result["tmdb_url"] = f"https://www.themoviedb.org/tv/{details['id']}"
    
    return result


async def enrich_anime_metadata(
    kitsu_client: KitsuClient,
    query: str
) -> Dict[str, Any]:
    """
    Enrich anime metadata from Kitsu API (public, no auth needed).
    
    Returns canonical title, year, episode count, rating for Telegram caption.
    """
    result = {
        "title": query,
        "year": None,
        "episode_count": None,
        "rating": None,
        "kitsu_url": None,
    }
    
    # Search Kitsu
    anime_data = await kitsu_client.search_anime(query)
    if not anime_data:
        return result
    
    # Get detailed info by ID
    details = await kitsu_client.search_by_anime_id(anime_data["id"])
    if not details:
        return result
    
    # Populate result
    result["title"] = details.get("title", query)
    result["year"] = details.get("year")
    result["episode_count"] = details.get("episode_count")
    result["rating"] = details.get("rating")
    
    # Kitsu URL
    if details.get("id"):
        result["kitsu_url"] = f"https://kitsu.io/anime/{details['id']}"
    
    return result


async def generate_clean_caption(
    tmdb_client: TMDBClient,
    kitsu_client: KitsuClient,
    movie_metadata: Dict[str, Any],
    anime_metadata: Dict[str, Any],
    quality: str,
    codec: str,
    file_size: str,
    resolution: str = ""
) -> str:
    """
    Generate a clean, structured caption with zero spam tags.
    
    Format:
    🎬 Title (Year)
    📺 Quality: {quality} {codec}
    💾 File Size: {file_size}
    {'📊 Rating: ...' if rating else ''}
    {'🔗 Kitsu/IMDb link: ...' if applicable}
    """
    lines = []
    
    # Title with year
    title = movie_metadata.get("title", "")
    year = movie_metadata.get("year")
    
    if anime_metadata.get("year") and not year:
        # Use anime year if movie doesn't have one
        year = anime_metadata.get("year")
    
    # Build title line
    if year:
        title_line = f"🎬 {title} ({year})"
    else:
        title_line = f"🎬 {title}"
    
    lines.append(title_line)
    
    # Quality and codec
    quality_codec = f"📺 Quality: {quality}"
    if codec:
        quality_codec += f" {codec}"
    lines.append(quality_codec)
    
    # File size
    lines.append(f"💾 File Size: {file_size}")
    
    # Rating information
    tmdb_rating = movie_metadata.get("rating")
    anime_rating = anime_metadata.get("rating")
    
    rating_parts = []
    if tmdb_rating:
        rating_parts.append(f"IMDb {tmdb_rating}/10")
    if anime_rating:
        rating_parts.append(f"Kitsu {anime_rating}/10")
    
    if rating_parts:
        lines.append(f"📊 {' / '.join(rating_parts)}")
    
    # Link information
    links = []
    if movie_metadata.get("tmdb_url"):
        links.append(f"TMDB: {movie_metadata['tmdb_url']}")
    if kitsu_metadata := anime_metadata.get("kitsu_url"):
        links.append(f"Kitsu: {kitsu_metadata}")
    if movie_metadata.get("imdb_id"):
        links.append(f"IMDb: https://imdb.com/title/{movie_metadata['imdb_id']}")
    
    if links:
        lines.append(f"🔗 {' | '.join(links)}")
    
    return "\n".join(lines)


# ── Export ────────────────────────────────────────────────────────────────────
__all__ = [
    "TMDBClient", "KitsuClient", "TVDBClient",
    "enrich_movie_metadata", "enrich_tv_series_metadata",
    "enrich_anime_metadata", "generate_clean_caption",
    "TMDB_BASE_URL", "TMDB_IMAGE_BASE", "KITSU_BASE_URL",
]