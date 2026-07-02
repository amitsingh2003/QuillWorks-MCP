from themes.ppt_theme_engine import PptCreativeTheme
from themes import register_theme

# 11. Warli
warli = PptCreativeTheme(
    name="warli",
    display_name="Warli",
    category="indian_heritage",
    description="White geometry on terracotta",
    mood_hint="Write with simple, grounded, and community-focused language.",
    title_hero_css_override="""
.slide { background: #4A2C0A; border: 20px solid #F5F5DC; overflow: hidden; }
.slide::before { content: '▲▼▲▼▲▼▲▼▲▼▲▼▲▼▲▼▲▼▲▼▲▼▲▼▲▼▲▼▲▼▲▼▲▼▲▼▲▼▲▼'; position: absolute; top: -10px; left: 0; right: 0; color: #F5F5DC; font-size: 24px; letter-spacing: 5px; text-align: center; }
.slide::after { content: '▼▲▼▲▼▲▼▲▼▲▼▲▼▲▼▲▼▲▼▲▼▲▼▲▼▲▼▲▼▲▼▲▼▲▼▲▼▲▼▲'; position: absolute; bottom: -10px; left: 0; right: 0; color: #F5F5DC; font-size: 24px; letter-spacing: 5px; text-align: center; }
.wrap { position: absolute; left: 100px; right: 100px; top: 50%; transform: translateY(-50%); text-align: center; border: 2px solid #F5F5DC; padding: 60px; }
.title { font-size: 70px; font-weight: 700; color: #F5F5DC; font-family: 'Segoe UI', sans-serif; text-transform: uppercase; letter-spacing: 2px; }
.kicker { font-size: 20px; font-weight: 400; color: #F5F5DC; letter-spacing: 8px; margin-bottom: 30px; text-transform: uppercase; }
.sub { font-size: 24px; font-weight: 300; color: rgba(245, 245, 220, 0.8); margin-top: 30px; }
.rule { width: 100px; height: 4px; background: #F5F5DC; margin: 40px auto; }
.meta { position: absolute; right: 100px; bottom: 40px; font-size: 16px; color: #F5F5DC; z-index: 10; }
""",
    section_hero_css_override="""
.slide { background: #4A2C0A; }
.wrap { position: absolute; left: 120px; right: 120px; top: 50%; transform: translateY(-50%); text-align: center; border: 4px solid #F5F5DC; padding: 80px; }
.title { font-size: 64px; font-weight: 700; color: #F5F5DC; text-transform: uppercase; }
.num { display: none; }
.kicker { font-size: 22px; font-weight: 400; color: #F5F5DC; margin-bottom: 20px; letter-spacing: 6px; text-transform: uppercase; }
""",
    content_header_css_override="""
.slide { background: #F5F5DC; }
.title { position: absolute; left: 60px; top: 40px; font-size: 40px; font-weight: 700; color: #4A2C0A; text-transform: uppercase; border-bottom: 4px solid #4A2C0A; padding-bottom: 10px; }
.rule { display: none; }
.row { position: absolute; left: 60px; right: 60px; top: 54%; transform: translateY(-50%); display: flex; gap: 30px; justify-content: center; align-items: stretch; }
.card { flex: 1; background: #FFFFFF; border: 2px solid #4A2C0A; text-align: center; display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 30px; color: #4A2C0A; }
""",
    closing_hero_css_override="""
.slide { background: #4A2C0A; display: flex; flex-direction: column; align-items: center; justify-content: center; border: 20px solid #F5F5DC; }
.head { font-size: 90px; font-weight: 700; color: #F5F5DC; text-transform: uppercase; }
.rule { width: 150px; height: 4px; background: #F5F5DC; margin: 40px 0; }
.chips { display: flex; gap: 20px; flex-wrap: wrap; justify-content: center; max-width: 1040px; }
.chip { background: transparent; border: 2px solid #F5F5DC; color: #F5F5DC; font-size: 20px; font-weight: 400; padding: 15px 30px; text-transform: uppercase; }
""",
    accent_color="#4A2C0A",
    background_color="#F5F5DC",
    text_color="#333333",
    heading_font="Segoe UI",
    body_font="Segoe UI"
)
register_theme(warli)

# 12. Madhubani
madhubani = PptCreativeTheme(
    name="madhubani",
    display_name="Madhubani",
    category="indian_heritage",
    description="Folk art borders, vibrant colors",
    mood_hint="Write with vibrant, rich, and culturally connected tone.",
    title_hero_css_override="""
.slide { background: #FFFBF0; border: 15px solid #CC2936; overflow: hidden; }
.slide::before { content: ''; position: absolute; top: 15px; left: 15px; right: 15px; bottom: 15px; border: 4px solid #1E4E79; }
.wrap { position: absolute; left: 100px; right: 100px; top: 50%; transform: translateY(-50%); text-align: center; }
.title { font-size: 75px; font-weight: 700; color: #CC2936; font-family: 'Georgia', serif; }
.kicker { font-size: 18px; font-weight: 700; color: #1E4E79; letter-spacing: 6px; margin-bottom: 25px; text-transform: uppercase; }
.sub { font-size: 26px; font-weight: 400; color: #F29C38; margin-top: 30px; font-style: italic; }
.rule { width: 120px; height: 6px; background: #CC2936; margin: 30px auto; border-radius: 3px; }
.meta { position: absolute; left: 0; right: 0; bottom: 50px; text-align: center; font-size: 16px; color: #1E4E79; font-weight: 700; }
""",
    section_hero_css_override="""
.slide { background: #CC2936; border: 10px solid #F29C38; }
.wrap { position: absolute; left: 120px; right: 120px; top: 50%; transform: translateY(-50%); text-align: center; background: #FFFBF0; padding: 60px; border: 4px solid #1E4E79; }
.title { font-size: 64px; font-weight: 700; color: #CC2936; font-family: 'Georgia', serif; }
.num { display: none; }
.kicker { font-size: 20px; font-weight: 700; color: #F29C38; margin-bottom: 20px; text-transform: uppercase; letter-spacing: 4px; }
""",
    content_header_css_override="""
.slide { background: #FFFBF0; }
.title { position: absolute; left: 60px; top: 40px; font-size: 42px; font-weight: 700; color: #CC2936; font-family: 'Georgia', serif; }
.rule { position: absolute; left: 60px; top: 100px; width: 150px; height: 6px; background: #F29C38; border-radius: 3px; }
.row { position: absolute; left: 60px; right: 60px; top: 54%; transform: translateY(-50%); display: flex; gap: 30px; justify-content: center; align-items: stretch; }
.card { flex: 1; background: #FFFFFF; border: 3px solid #1E4E79; text-align: center; display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 30px; }
""",
    closing_hero_css_override="""
.slide { background: #FFFBF0; display: flex; flex-direction: column; align-items: center; justify-content: center; border: 15px solid #1E4E79; }
.slide::before { content: ''; position: absolute; top: 15px; left: 15px; right: 15px; bottom: 15px; border: 4px solid #CC2936; }
.head { font-size: 90px; font-weight: 700; color: #CC2936; font-family: 'Georgia', serif; }
.rule { width: 150px; height: 6px; background: #F29C38; margin: 40px 0; border-radius: 3px; }
.chips { display: flex; gap: 20px; flex-wrap: wrap; justify-content: center; max-width: 1040px; z-index: 10; }
.chip { background: #1E4E79; color: #FFFFFF; font-size: 20px; font-weight: 700; padding: 15px 30px; border-radius: 20px; }
""",
    accent_color="#CC2936",
    background_color="#FFFBF0",
    text_color="#1E4E79",
    heading_font="Georgia",
    body_font="Segoe UI"
)
register_theme(madhubani)

# 13. Pichwai
pichwai = PptCreativeTheme(
    name="pichwai",
    display_name="Pichwai",
    category="indian_heritage",
    description="Deep navy + gold lotus",
    mood_hint="Use reverent, dignified language. Emphasize depth and heritage.",
    title_hero_css_override="""
.slide { background: linear-gradient(180deg, #0A192F 0%, #16213E 100%); overflow: hidden; }
.slide::before { content: '❀ ❀ ❀ ❀ ❀'; position: absolute; top: 30px; left: 0; right: 0; text-align: center; color: #D4AF37; font-size: 30px; letter-spacing: 60px; opacity: 0.6; }
.wrap { position: absolute; left: 100px; right: 100px; top: 50%; transform: translateY(-50%); text-align: center; }
.title { font-size: 80px; font-weight: 400; color: #D4AF37; font-family: 'Georgia', serif; }
.kicker { font-size: 18px; font-weight: 300; color: #E8DCC2; letter-spacing: 6px; margin-bottom: 30px; text-transform: uppercase; }
.sub { font-size: 24px; font-weight: 300; color: #C9A96E; margin-top: 30px; font-style: italic; }
.rule { width: 100px; height: 2px; background: #D4AF37; margin: 40px auto; }
.meta { position: absolute; left: 0; right: 0; bottom: 50px; text-align: center; font-size: 16px; color: #D4AF37; letter-spacing: 2px; text-transform: uppercase; }
""",
    section_hero_css_override="""
.slide { background: #16213E; border: 2px solid #D4AF37; }
.wrap { position: absolute; left: 120px; right: 120px; top: 50%; transform: translateY(-50%); text-align: center; border-top: 1px solid #D4AF37; border-bottom: 1px solid #D4AF37; padding: 60px 0; }
.title { font-size: 64px; font-weight: 400; color: #D4AF37; font-family: 'Georgia', serif; }
.num { display: none; }
.kicker { font-size: 18px; font-weight: 300; color: #E8DCC2; margin-bottom: 20px; text-transform: uppercase; letter-spacing: 8px; }
""",
    content_header_css_override="""
.slide { background: #FDFCDC; }
.title { position: absolute; left: 60px; top: 40px; font-size: 40px; font-weight: 400; color: #0A192F; font-family: 'Georgia', serif; }
.rule { position: absolute; left: 60px; top: 100px; width: 120px; height: 2px; background: #D4AF37; }
.row { position: absolute; left: 60px; right: 60px; top: 54%; transform: translateY(-50%); display: flex; gap: 30px; justify-content: center; align-items: stretch; }
.card { flex: 1; background: #FFFFFF; border: 1px solid #D4AF37; text-align: center; display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 30px; color: #0A192F; }
""",
    closing_hero_css_override="""
.slide { background: #0A192F; display: flex; flex-direction: column; align-items: center; justify-content: center; border: 4px solid #D4AF37; }
.head { font-size: 90px; font-weight: 400; color: #D4AF37; font-family: 'Georgia', serif; }
.rule { width: 150px; height: 2px; background: #D4AF37; margin: 50px 0; }
.chips { display: flex; gap: 20px; flex-wrap: wrap; justify-content: center; max-width: 1040px; }
.chip { background: transparent; border: 1px solid #D4AF37; color: #E8DCC2; font-size: 18px; font-weight: 300; padding: 12px 25px; text-transform: uppercase; letter-spacing: 2px; }
""",
    accent_color="#D4AF37",
    background_color="#FDFCDC",
    text_color="#0A192F",
    heading_font="Georgia",
    body_font="Segoe UI"
)
register_theme(pichwai)

# 14. Gond
gond = PptCreativeTheme(
    name="gond",
    display_name="Gond Art",
    category="indian_heritage",
    description="Vibrant, dotted patterns",
    mood_hint="Write with energetic, natural, and expressive tone.",
    title_hero_css_override="""
.slide { background: #0D0D0D; overflow: hidden; }
.slide::before { content: ''; position: absolute; top: 0; left: 0; right: 0; bottom: 0; background-image: radial-gradient(#FF6B00 2px, transparent 2px), radial-gradient(#F2C94C 2px, transparent 2px); background-size: 30px 30px, 30px 30px; background-position: 0 0, 15px 15px; opacity: 0.3; }
.wrap { position: absolute; left: 100px; right: 100px; top: 50%; transform: translateY(-50%); text-align: center; z-index: 10; background: rgba(13, 13, 13, 0.8); padding: 60px; border-radius: 20px; border: 2px dashed #FF6B00; }
.title { font-size: 80px; font-weight: 800; color: #FF6B00; font-family: 'Segoe UI', sans-serif; letter-spacing: 2px; }
.kicker { font-size: 20px; font-weight: 600; color: #F2C94C; letter-spacing: 6px; margin-bottom: 20px; text-transform: uppercase; }
.sub { font-size: 26px; font-weight: 400; color: #FFFFFF; margin-top: 30px; }
.rule { width: 120px; height: 6px; background: #F2C94C; margin: 30px auto; border-radius: 3px; }
.meta { position: absolute; left: 0; right: 0; bottom: -30px; text-align: center; font-size: 16px; color: #F2C94C; }
""",
    section_hero_css_override="""
.slide { background: #FF6B00; overflow: hidden; }
.slide::before { content: ''; position: absolute; top: 0; left: 0; right: 0; bottom: 0; background-image: radial-gradient(#0D0D0D 3px, transparent 3px); background-size: 20px 20px; opacity: 0.2; }
.wrap { position: absolute; left: 120px; right: 120px; top: 50%; transform: translateY(-50%); text-align: center; z-index: 10; background: #0D0D0D; padding: 60px; border-radius: 30px; }
.title { font-size: 64px; font-weight: 800; color: #F2C94C; }
.num { display: none; }
.kicker { font-size: 22px; font-weight: 600; color: #FF6B00; margin-bottom: 20px; text-transform: uppercase; letter-spacing: 4px; }
""",
    content_header_css_override="""
.slide { background: #F4F4F4; }
.title { position: absolute; left: 60px; top: 40px; font-size: 42px; font-weight: 800; color: #FF6B00; }
.rule { position: absolute; left: 60px; top: 100px; width: 120px; height: 6px; background: #0D0D0D; border-radius: 3px; }
.row { position: absolute; left: 60px; right: 60px; top: 54%; transform: translateY(-50%); display: flex; gap: 30px; justify-content: center; align-items: stretch; }
.card { flex: 1; background: #FFFFFF; border: 2px dashed #FF6B00; border-radius: 15px; text-align: center; display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 30px; color: #0D0D0D; }
""",
    closing_hero_css_override="""
.slide { background: #0D0D0D; display: flex; flex-direction: column; align-items: center; justify-content: center; overflow: hidden; }
.slide::before { content: ''; position: absolute; top: 0; left: 0; right: 0; bottom: 0; background-image: radial-gradient(#FF6B00 2px, transparent 2px); background-size: 25px 25px; opacity: 0.3; }
.head { font-size: 90px; font-weight: 800; color: #F2C94C; z-index: 10; text-shadow: 2px 2px 0px #FF6B00; }
.rule { width: 150px; height: 6px; background: #FF6B00; margin: 40px 0; border-radius: 3px; z-index: 10; }
.chips { display: flex; gap: 20px; flex-wrap: wrap; justify-content: center; max-width: 1040px; z-index: 10; }
.chip { background: #FF6B00; color: #0D0D0D; font-size: 20px; font-weight: 700; padding: 15px 30px; border-radius: 20px; }
""",
    accent_color="#FF6B00",
    background_color="#F4F4F4",
    text_color="#0D0D0D",
    heading_font="Segoe UI",
    body_font="Segoe UI"
)
register_theme(gond)

# 15. Tanjore
tanjore = PptCreativeTheme(
    name="tanjore",
    display_name="Tanjore Gold",
    category="indian_heritage",
    description="Jewels + gold foil opulence",
    mood_hint="Write with gravitas and richness. Emphasize excellence.",
    title_hero_css_override="""
.slide { background: #6B1A1A; border: 15px solid #D4AF37; overflow: hidden; }
.slide::before { content: ''; position: absolute; top: 10px; left: 10px; right: 10px; bottom: 10px; border: 4px double #D4AF37; }
.slide::after { content: ''; position: absolute; top: 25px; left: 25px; right: 25px; bottom: 25px; border: 1px solid #D4AF37; }
.wrap { position: absolute; left: 100px; right: 100px; top: 50%; transform: translateY(-50%); text-align: center; background: rgba(107, 26, 26, 0.8); padding: 50px; }
.title { font-size: 80px; font-weight: 700; color: #D4AF37; font-family: 'Georgia', serif; text-shadow: 2px 2px 4px rgba(0,0,0,0.5); }
.kicker { font-size: 18px; font-weight: 700; color: #E8DCC2; letter-spacing: 6px; margin-bottom: 25px; text-transform: uppercase; }
.sub { font-size: 24px; font-weight: 400; color: #F0E6D2; margin-top: 30px; font-style: italic; }
.rule { width: 140px; height: 4px; background: #2E8B57; margin: 30px auto; border-radius: 2px; }
.meta { display: none; }
""",
    section_hero_css_override="""
.slide { background: #6B1A1A; border: 8px solid #D4AF37; }
.wrap { position: absolute; left: 120px; right: 120px; top: 50%; transform: translateY(-50%); text-align: center; padding: 60px; border: 2px solid #D4AF37; }
.title { font-size: 64px; font-weight: 700; color: #D4AF37; font-family: 'Georgia', serif; }
.num { display: none; }
.kicker { font-size: 20px; font-weight: 700; color: #2E8B57; margin-bottom: 20px; text-transform: uppercase; letter-spacing: 4px; }
""",
    content_header_css_override="""
.slide { background: #FFFBF0; }
.title { position: absolute; left: 60px; top: 40px; font-size: 42px; font-weight: 700; color: #6B1A1A; font-family: 'Georgia', serif; }
.rule { position: absolute; left: 60px; top: 100px; width: 150px; height: 4px; background: #D4AF37; }
.row { position: absolute; left: 60px; right: 60px; top: 54%; transform: translateY(-50%); display: flex; gap: 30px; justify-content: center; align-items: stretch; }
.card { flex: 1; background: #FFFFFF; border: 2px solid #D4AF37; border-top: 6px solid #6B1A1A; box-shadow: 0 4px 10px rgba(0,0,0,0.1); text-align: center; display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 30px; }
""",
    closing_hero_css_override="""
.slide { background: #6B1A1A; display: flex; flex-direction: column; align-items: center; justify-content: center; border: 15px solid #D4AF37; }
.slide::before { content: ''; position: absolute; top: 15px; left: 15px; right: 15px; bottom: 15px; border: 4px double #D4AF37; }
.head { font-size: 90px; font-weight: 700; color: #D4AF37; font-family: 'Georgia', serif; text-shadow: 2px 2px 4px rgba(0,0,0,0.5); z-index: 10; }
.rule { width: 150px; height: 4px; background: #2E8B57; margin: 40px 0; z-index: 10; }
.chips { display: flex; gap: 20px; flex-wrap: wrap; justify-content: center; max-width: 1040px; z-index: 10; }
.chip { background: #D4AF37; color: #6B1A1A; font-size: 20px; font-weight: 700; padding: 15px 30px; border-radius: 5px; }
""",
    accent_color="#D4AF37",
    background_color="#FFFBF0",
    text_color="#333333",
    heading_font="Georgia",
    body_font="Georgia"
)
register_theme(tanjore)

# 16. Mughal
mughal = PptCreativeTheme(
    name="mughal",
    display_name="Mughal Miniature",
    category="indian_heritage",
    description="Imperial arabesque borders",
    mood_hint="Write with imperial elegance. Use refined, formal diction.",
    title_hero_css_override="""
.slide { background: #FDFCDC; border: 12px solid #1A3626; overflow: hidden; }
.slide::before { content: ''; position: absolute; top: 12px; left: 12px; right: 12px; bottom: 12px; border: 2px solid #D4AF37; }
.wrap { position: absolute; left: 120px; right: 120px; top: 50%; transform: translateY(-50%); text-align: center; }
.title { font-size: 72px; font-weight: 400; color: #1A3626; font-family: 'Georgia', serif; letter-spacing: 1px; }
.kicker { font-size: 16px; font-weight: 600; color: #8B2500; letter-spacing: 6px; margin-bottom: 30px; text-transform: uppercase; }
.sub { font-size: 24px; font-weight: 400; color: #5C4033; margin-top: 30px; font-style: italic; }
.rule { width: 80px; height: 2px; background: #D4AF37; margin: 40px auto; position: relative; }
.rule::before, .rule::after { content: '◈'; position: absolute; color: #D4AF37; font-size: 14px; top: -10px; }
.rule::before { left: -20px; }
.rule::after { right: -20px; }
.meta { position: absolute; left: 0; right: 0; bottom: 40px; text-align: center; font-size: 14px; color: #8B2500; text-transform: uppercase; letter-spacing: 3px; }
""",
    section_hero_css_override="""
.slide { background: #1A3626; border: 8px solid #D4AF37; }
.wrap { position: absolute; left: 120px; right: 120px; top: 50%; transform: translateY(-50%); text-align: center; border: 1px solid #D4AF37; padding: 60px 0; }
.title { font-size: 60px; font-weight: 400; color: #FDFCDC; font-family: 'Georgia', serif; }
.num { display: none; }
.kicker { font-size: 18px; font-weight: 600; color: #D4AF37; margin-bottom: 20px; text-transform: uppercase; letter-spacing: 6px; }
""",
    content_header_css_override="""
.slide { background: #FDFCDC; }
.title { position: absolute; left: 60px; top: 40px; font-size: 38px; font-weight: 400; color: #1A3626; font-family: 'Georgia', serif; }
.rule { position: absolute; left: 60px; top: 95px; width: 100px; height: 2px; background: #D4AF37; }
.row { position: absolute; left: 60px; right: 60px; top: 54%; transform: translateY(-50%); display: flex; gap: 30px; justify-content: center; align-items: stretch; }
.card { flex: 1; background: #FFFFFF; border: 1px solid #D4AF37; box-shadow: 0 4px 10px rgba(0,0,0,0.05); text-align: center; display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 30px; color: #1A3626; }
""",
    closing_hero_css_override="""
.slide { background: #FDFCDC; display: flex; flex-direction: column; align-items: center; justify-content: center; border: 12px solid #1A3626; }
.head { font-size: 80px; font-weight: 400; color: #1A3626; font-family: 'Georgia', serif; }
.rule { width: 120px; height: 2px; background: #D4AF37; margin: 40px 0; }
.chips { display: flex; gap: 20px; flex-wrap: wrap; justify-content: center; max-width: 1040px; }
.chip { background: #1A3626; color: #FDFCDC; font-size: 18px; font-weight: 400; padding: 12px 25px; border-radius: 4px; border: 1px solid #D4AF37; }
""",
    accent_color="#1A3626",
    background_color="#FDFCDC",
    text_color="#333333",
    heading_font="Georgia",
    body_font="Georgia"
)
register_theme(mughal)

# 17. Kalamkari
kalamkari = PptCreativeTheme(
    name="kalamkari",
    display_name="Kalamkari",
    category="indian_heritage",
    description="Block-print floral cotton",
    mood_hint="Write with earthy, traditional, and crafted tone.",
    title_hero_css_override="""
.slide { background: #F5E6C8; border: 10px solid #8B2500; overflow: hidden; }
.slide::before { content: '❀ ✿ ❀ ✿ ❀ ✿ ❀ ✿'; position: absolute; top: -10px; left: 0; right: 0; color: #4A5D23; font-size: 24px; letter-spacing: 20px; text-align: center; opacity: 0.5; }
.wrap { position: absolute; left: 100px; right: 100px; top: 50%; transform: translateY(-50%); text-align: center; border: 2px dashed #8B2500; padding: 60px; background: rgba(245, 230, 200, 0.9); }
.title { font-size: 72px; font-weight: 700; color: #8B2500; font-family: 'Georgia', serif; }
.kicker { font-size: 18px; font-weight: 700; color: #4A5D23; letter-spacing: 6px; margin-bottom: 25px; text-transform: uppercase; }
.sub { font-size: 26px; font-weight: 400; color: #8B2500; margin-top: 30px; font-style: italic; opacity: 0.8; }
.rule { width: 100px; height: 4px; background: #8B2500; margin: 30px auto; }
.meta { position: absolute; right: 100px; bottom: -30px; font-size: 16px; color: #8B2500; }
""",
    section_hero_css_override="""
.slide { background: #8B2500; }
.wrap { position: absolute; left: 120px; right: 120px; top: 50%; transform: translateY(-50%); text-align: center; background: #F5E6C8; padding: 60px; border: 4px solid #4A5D23; }
.title { font-size: 64px; font-weight: 700; color: #8B2500; font-family: 'Georgia', serif; }
.num { display: none; }
.kicker { font-size: 20px; font-weight: 700; color: #4A5D23; margin-bottom: 20px; text-transform: uppercase; letter-spacing: 4px; }
""",
    content_header_css_override="""
.slide { background: #F5E6C8; }
.title { position: absolute; left: 60px; top: 40px; font-size: 42px; font-weight: 700; color: #8B2500; font-family: 'Georgia', serif; }
.rule { position: absolute; left: 60px; top: 100px; width: 120px; height: 4px; background: #4A5D23; }
.row { position: absolute; left: 60px; right: 60px; top: 54%; transform: translateY(-50%); display: flex; gap: 30px; justify-content: center; align-items: stretch; }
.card { flex: 1; background: #FFFFFF; border: 2px solid #8B2500; text-align: center; display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 30px; color: #333333; }
""",
    closing_hero_css_override="""
.slide { background: #F5E6C8; display: flex; flex-direction: column; align-items: center; justify-content: center; border: 15px solid #8B2500; }
.head { font-size: 90px; font-weight: 700; color: #8B2500; font-family: 'Georgia', serif; z-index: 10; }
.rule { width: 150px; height: 4px; background: #4A5D23; margin: 40px 0; z-index: 10; }
.chips { display: flex; gap: 20px; flex-wrap: wrap; justify-content: center; max-width: 1040px; z-index: 10; }
.chip { background: #4A5D23; color: #F5E6C8; font-size: 20px; font-weight: 700; padding: 15px 30px; }
""",
    accent_color="#8B2500",
    background_color="#F5E6C8",
    text_color="#333333",
    heading_font="Georgia",
    body_font="Segoe UI"
)
register_theme(kalamkari)

# 18. Pattachitra
pattachitra = PptCreativeTheme(
    name="pattachitra",
    display_name="Pattachitra",
    category="indian_heritage",
    description="Devotional scroll panels",
    mood_hint="Write with narrative, continuous, and highly structured tone.",
    title_hero_css_override="""
.slide { background: #C0392B; border: 8px solid #F1C40F; overflow: hidden; }
.slide::before { content: ''; position: absolute; top: 8px; left: 8px; right: 8px; bottom: 8px; border: 4px solid #2C3E50; }
.wrap { position: absolute; left: 120px; right: 120px; top: 50%; transform: translateY(-50%); text-align: center; background: #FDFEFE; padding: 50px; border: 4px solid #C0392B; }
.title { font-size: 68px; font-weight: 800; color: #C0392B; font-family: 'Georgia', serif; text-transform: uppercase; }
.kicker { font-size: 18px; font-weight: 700; color: #2C3E50; letter-spacing: 6px; margin-bottom: 25px; text-transform: uppercase; }
.sub { font-size: 24px; font-weight: 400; color: #E67E22; margin-top: 30px; }
.rule { width: 120px; height: 6px; background: #F1C40F; margin: 30px auto; }
.meta { position: absolute; left: 0; right: 0; bottom: -30px; text-align: center; font-size: 14px; color: #2C3E50; }
""",
    section_hero_css_override="""
.slide { background: #C0392B; border: 8px solid #F1C40F; }
.wrap { position: absolute; left: 120px; right: 120px; top: 50%; transform: translateY(-50%); text-align: center; background: #FDFEFE; padding: 60px; border: 4px solid #C0392B; }
.title { font-size: 64px; font-weight: 800; color: #C0392B; font-family: 'Georgia', serif; }
.num { display: none; }
.kicker { font-size: 20px; font-weight: 700; color: #E67E22; margin-bottom: 20px; text-transform: uppercase; letter-spacing: 4px; }
""",
    content_header_css_override="""
.slide { background: #FDFEFE; border: 4px solid #C0392B; }
.title { position: absolute; left: 60px; top: 40px; font-size: 42px; font-weight: 800; color: #C0392B; font-family: 'Georgia', serif; text-transform: uppercase; }
.rule { position: absolute; left: 60px; top: 100px; width: 150px; height: 6px; background: #F1C40F; }
.row { position: absolute; left: 60px; right: 60px; top: 54%; transform: translateY(-50%); display: flex; gap: 30px; justify-content: center; align-items: stretch; }
.card { flex: 1; background: #FFFFFF; border: 2px solid #2C3E50; border-top: 8px solid #C0392B; text-align: center; display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 30px; color: #333333; }
""",
    closing_hero_css_override="""
.slide { background: #FDFEFE; display: flex; flex-direction: column; align-items: center; justify-content: center; border: 12px solid #C0392B; }
.slide::before { content: ''; position: absolute; top: 12px; left: 12px; right: 12px; bottom: 12px; border: 4px solid #F1C40F; }
.head { font-size: 90px; font-weight: 800; color: #C0392B; font-family: 'Georgia', serif; z-index: 10; text-transform: uppercase; }
.rule { width: 150px; height: 6px; background: #F1C40F; margin: 40px 0; z-index: 10; }
.chips { display: flex; gap: 20px; flex-wrap: wrap; justify-content: center; max-width: 1040px; z-index: 10; }
.chip { background: #2C3E50; color: #FDFEFE; font-size: 20px; font-weight: 700; padding: 15px 30px; }
""",
    accent_color="#C0392B",
    background_color="#FDFEFE",
    text_color="#2C3E50",
    heading_font="Georgia",
    body_font="Segoe UI"
)
register_theme(pattachitra)

# 19. Phad
phad = PptCreativeTheme(
    name="phad",
    display_name="Phad Painting",
    category="indian_heritage",
    description="Horizontal narrative strip",
    mood_hint="Write as a continuous narrative. Be descriptive and vivid.",
    title_hero_css_override="""
.slide { background: #FFFBF0; border-top: 20px solid #CC1A1A; border-bottom: 20px solid #CC1A1A; overflow: hidden; }
.wrap { position: absolute; left: 100px; right: 100px; top: 50%; transform: translateY(-50%); text-align: center; }
.title { font-size: 75px; font-weight: 700; color: #CC1A1A; font-family: 'Georgia', serif; }
.kicker { font-size: 18px; font-weight: 700; color: #1E4E79; letter-spacing: 6px; margin-bottom: 25px; text-transform: uppercase; }
.sub { font-size: 26px; font-weight: 400; color: #2E8B57; margin-top: 30px; font-style: italic; }
.rule { width: 100%; height: 4px; background: #CC1A1A; margin: 30px 0; }
.meta { position: absolute; left: 0; right: 0; bottom: 50px; text-align: center; font-size: 16px; color: #1E4E79; font-weight: 700; }
""",
    section_hero_css_override="""
.slide { background: #CC1A1A; }
.wrap { position: absolute; left: 0; right: 0; top: 50%; transform: translateY(-50%); text-align: center; background: #FFFBF0; padding: 60px 100px; border-top: 4px solid #1E4E79; border-bottom: 4px solid #1E4E79; }
.title { font-size: 64px; font-weight: 700; color: #CC1A1A; font-family: 'Georgia', serif; }
.num { display: none; }
.kicker { font-size: 20px; font-weight: 700; color: #2E8B57; margin-bottom: 20px; text-transform: uppercase; letter-spacing: 4px; }
""",
    content_header_css_override="""
.slide { background: #FFFBF0; border-bottom: 8px solid #CC1A1A; }
.title { position: absolute; left: 60px; top: 40px; font-size: 42px; font-weight: 700; color: #CC1A1A; font-family: 'Georgia', serif; }
.rule { position: absolute; left: 60px; top: 100px; width: 150px; height: 4px; background: #1E4E79; }
.row { position: absolute; left: 60px; right: 60px; top: 54%; transform: translateY(-50%); display: flex; gap: 30px; justify-content: center; align-items: stretch; }
.card { flex: 1; background: #FFFFFF; border-left: 4px solid #CC1A1A; border-right: 4px solid #CC1A1A; text-align: center; display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 30px; color: #333333; }
""",
    closing_hero_css_override="""
.slide { background: #FFFBF0; display: flex; flex-direction: column; align-items: center; justify-content: center; border-top: 20px solid #CC1A1A; border-bottom: 20px solid #CC1A1A; }
.head { font-size: 90px; font-weight: 700; color: #CC1A1A; font-family: 'Georgia', serif; }
.rule { width: 100%; height: 4px; background: #1E4E79; margin: 40px 0; }
.chips { display: flex; gap: 20px; flex-wrap: wrap; justify-content: center; max-width: 1040px; z-index: 10; }
.chip { background: #1E4E79; color: #FFFFFF; font-size: 20px; font-weight: 700; padding: 15px 30px; }
""",
    accent_color="#CC1A1A",
    background_color="#FFFBF0",
    text_color="#1E4E79",
    heading_font="Georgia",
    body_font="Segoe UI"
)
register_theme(phad)

# 20. Rogan
rogan = PptCreativeTheme(
    name="rogan",
    display_name="Rogan Art",
    category="indian_heritage",
    description="Mirror-symmetric tree of life",
    mood_hint="Write with symmetry, balance, and bold confidence.",
    title_hero_css_override="""
.slide { background: #000000; overflow: hidden; }
.slide::before, .slide::after { content: '❦'; position: absolute; top: 50%; transform: translateY(-50%); font-size: 400px; color: rgba(204, 0, 0, 0.3); }
.slide::before { left: -100px; }
.slide::after { right: -100px; transform: translateY(-50%) scaleX(-1); }
.wrap { position: absolute; left: 120px; right: 120px; top: 50%; transform: translateY(-50%); text-align: center; z-index: 10; background: rgba(0,0,0,0.7); padding: 40px; border-left: 2px solid #CC0000; border-right: 2px solid #CC0000; }
.title { font-size: 75px; font-weight: 400; color: #CC0000; font-family: 'Trebuchet MS', sans-serif; letter-spacing: 4px; text-transform: uppercase; }
.kicker { font-size: 18px; font-weight: 600; color: #FFFFFF; letter-spacing: 8px; margin-bottom: 25px; text-transform: uppercase; }
.sub { font-size: 24px; font-weight: 300; color: #CCCCCC; margin-top: 30px; letter-spacing: 2px; }
.rule { width: 120px; height: 2px; background: #CC0000; margin: 30px auto; }
.meta { position: absolute; left: 0; right: 0; bottom: 40px; text-align: center; font-size: 14px; color: #666666; text-transform: uppercase; letter-spacing: 4px; z-index: 10; }
""",
    section_hero_css_override="""
.slide { background: #CC0000; overflow: hidden; }
.wrap { position: absolute; left: 120px; right: 120px; top: 50%; transform: translateY(-50%); text-align: center; background: #000000; padding: 60px; border: 2px solid #FFFFFF; z-index: 10; }
.title { font-size: 64px; font-weight: 400; color: #FFFFFF; font-family: 'Trebuchet MS', sans-serif; text-transform: uppercase; letter-spacing: 4px; }
.num { display: none; }
.kicker { font-size: 18px; font-weight: 600; color: #CC0000; margin-bottom: 20px; text-transform: uppercase; letter-spacing: 6px; }
""",
    content_header_css_override="""
.slide { background: #111111; }
.title { position: absolute; left: 60px; top: 40px; font-size: 38px; font-weight: 400; color: #CC0000; font-family: 'Trebuchet MS', sans-serif; text-transform: uppercase; letter-spacing: 2px; }
.rule { position: absolute; left: 60px; top: 100px; width: 120px; height: 2px; background: #FFFFFF; }
.row { position: absolute; left: 60px; right: 60px; top: 54%; transform: translateY(-50%); display: flex; gap: 30px; justify-content: center; align-items: stretch; }
.card { flex: 1; background: #000000; border: 1px solid #CC0000; text-align: center; display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 30px; color: #FFFFFF; }
""",
    closing_hero_css_override="""
.slide { background: #000000; display: flex; flex-direction: column; align-items: center; justify-content: center; border-left: 20px solid #CC0000; border-right: 20px solid #CC0000; }
.head { font-size: 90px; font-weight: 400; color: #CC0000; font-family: 'Trebuchet MS', sans-serif; text-transform: uppercase; letter-spacing: 6px; }
.rule { width: 150px; height: 2px; background: #FFFFFF; margin: 40px 0; }
.chips { display: flex; gap: 20px; flex-wrap: wrap; justify-content: center; max-width: 1040px; }
.chip { background: transparent; border: 1px solid #CC0000; color: #FFFFFF; font-size: 18px; font-weight: 400; padding: 12px 24px; text-transform: uppercase; letter-spacing: 2px; }
""",
    accent_color="#CC0000",
    background_color="#111111",
    text_color="#FFFFFF",
    heading_font="Trebuchet MS",
    body_font="Segoe UI"
)
register_theme(rogan)
register_theme(warli)
register_theme(madhubani)
register_theme(pichwai)
register_theme(gond)
register_theme(tanjore)
register_theme(mughal)
register_theme(kalamkari)
register_theme(pattachitra)
register_theme(phad)
