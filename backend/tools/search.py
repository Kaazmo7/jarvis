from tavily import AsyncTavilyClient

from config import get_settings


async def web_search(query: str) -> str:
    client = AsyncTavilyClient(api_key=get_settings().tavily_api_key)
    results = await client.search(query, max_results=5)
    if not results.get("results"):
        return "No results found."
    return "\n\n".join(
        f"{r['title']}\n{r['content']}\nSource: {r['url']}"
        for r in results["results"]
    )
