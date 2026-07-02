import asyncio
from pathlib import Path
from tools.ppt_tools import scan_and_preview_ppt_impl, compile_ppt_impl
import shutil
import os

async def main():
    downloads = Path.home() / 'Downloads'
    
    for theme in ['holographic_aurora', 'warli']:
        print(f'Building {theme}...')
        res1 = await scan_and_preview_ppt_impl(
            workspace_path=Path.cwd(),
            doc_type='Project Overview Deck',
            status='Final',
            confidentiality='Public',
            diagrams='Auto',
            creative_theme=theme
        )
        job_id = res1.job_id
        print(f'Preview done. Job ID: {job_id}')
        
        res2 = await compile_ppt_impl(job_id)
        if hasattr(res2, 'output_path') and res2.output_path:
            out_file = Path(res2.output_path)
            dest = downloads / f'Final_Deck_{theme}.pptx'
            shutil.copy(out_file, dest)
            print(f'Saved to {dest}')
        else:
            print(f'Failed to compile PPT for {theme}')

if __name__ == '__main__':
    asyncio.run(main())
