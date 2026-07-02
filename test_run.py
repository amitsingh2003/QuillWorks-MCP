
from tools.ppt_tools import scan_and_preview_ppt_impl
import asyncio
from pathlib import Path
import logging

logging.basicConfig(level=logging.DEBUG)

async def main():
    print('Starting presentation generation...')
    result = await scan_and_preview_ppt_impl(
        workspace_path=Path.cwd(),
        doc_type='Project Overview Deck',
        status='Final',
        confidentiality='Public',
        diagrams='Auto',
        creative_theme='blueprint'
    )
    print(result)

if __name__ == '__main__':
    asyncio.run(main())

