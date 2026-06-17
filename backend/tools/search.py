import asyncio

from ddgs import DDGS


async def web_search(query: str) -> str:
    results = await asyncio.to_thread(DDGS().text, query, max_results=5)
    if not results:
        return "No results found."
    return "\n\n".join(
        f"{r['title']}\n{r['body']}\nSource: {r['href']}"
        for r in results
    )
