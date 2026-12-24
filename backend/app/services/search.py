from app.core.config import settings

def search_web(query: str, max_results: int = 5) -> list[dict]:
    if not settings.tavily_api_key:
        return [{
            "source_id": "web-demo-1", "title": "Demo search result (not a real source)",
            "url": None, "excerpt": f"Demo mode: no live source was retrieved for: {query}",
            "source_type": "web"
        }]
    from tavily import TavilyClient
    client = TavilyClient(api_key=settings.tavily_api_key)
    response = client.search(query=query, max_results=max_results, search_depth="advanced")
    results = []
    for i, item in enumerate(response.get("results", []), 1):
        results.append({
            "source_id": f"web-{i}", "title": item.get("title", "Untitled"),
            "url": item.get("url"), "excerpt": item.get("content", ""),
            "source_type": "web"
        })
    return results
