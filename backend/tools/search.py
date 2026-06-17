from duckduckgo_search import AsyncDDGS


async def web_search(query: str) -> str:
    async with AsyncDDGS() as ddgs:
        results = await ddgs.atext(query, max_results=5)
    if not results:
        return "No results found."
    return "\n\n".join(
        f"{r['title']}\n{r['body']}\nSource: {r['href']}"
        for r in results
    )
