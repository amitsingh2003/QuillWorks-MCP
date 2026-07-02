
import asyncio
from themes.ppt_theme_engine import PptCreativeTheme
from themes.themed_hero_slides import render_title_hero_themed
from themes import get_theme
import logging

logging.basicConfig(level=logging.INFO)

async def test_themes():
    # Test Holographic WebGL
    holo = get_theme('holographic_aurora')
    if holo:
        print('Testing Holographic Aurora (Shader Engine)...')
        res1 = render_title_hero_themed('Holographic', 'Shader Test', holo)
        print('Result saved as:', res1)
    
    # Test Warli Math SVG
    warli = get_theme('warli')
    if warli:
        print('\nTesting Warli (Geometry Engine)...')
        res2 = render_title_hero_themed('Warli Art', 'Trig Congruence Test', warli)
        print('Result saved as:', res2)
        
asyncio.run(test_themes())

