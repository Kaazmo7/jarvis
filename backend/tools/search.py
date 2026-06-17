# Phase 1d — Tavily web search tool
# pip install tavily-python  (uncomment in requirements.txt)
#
# from tavily import TavilyClient
# from config import get_settings
#
# def web_search(query: str) -> str:
#     client = TavilyClient(api_key=get_settings().tavily_api_key)
#     results = client.search(query, max_results=5)
#     return "\n\n".join(f"{r['title']}\n{r['content']}" for r in results["results"])
