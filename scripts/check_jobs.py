"""Shows what the Alumnx Jobs portal really returns, to check app/jobs.py against it. Search only.
Run: python -m scripts.check_jobs"""
import asyncio

from mcp import Client

from app import config, jobs


async def main():
    async with Client(config.ALUMNX_MCP_URL, read_timeout_seconds=30) as client:
        for tool in (await client.list_tools()).tools:
            print(f"\n{tool.name}{'' if tool.name in jobs.ALLOWED else '  (never used)'}\n  input: {tool.input_schema}")
        result = await client.call_tool("search_jobs_by_keyword", jobs.arguments_for(
            next(t for t in (await client.list_tools()).tools if t.name == "search_jobs_by_keyword").input_schema, "AI Engineer"))
        print("\nRaw result:", str([getattr(c, "text", c) for c in result.content])[:2500])
        parsed = jobs.parse(result.content[0].text)
        print(f"\nThe app understood {len(parsed)} jobs. First one:", parsed[:1])


if not config.ALUMNX_MCP_URL:
    raise SystemExit("Add ALUMNX_MCP_URL to .env first.")
try:
    asyncio.run(main())
except Exception as e:  # the link is a secret, so never print the full error
    raise SystemExit(f"Could not read the portal: {type(e).__name__}")
