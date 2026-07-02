from themes.ppt_theme_engine import PptCreativeTheme
from themes import register_theme

# 1. Neobrutalism
neobrutalism = PptCreativeTheme(
    name="neobrutalism",
    display_name="Neobrutalism",
    category="modern_global",
    description="Raw, bold black borders",
    mood_hint="Write directly. Be blunt. No filler words. Honesty over polish.",
    title_hero_css_override="""
.slide { background: #FFFFFF; border: 12px solid #000000; }
.wrap { position: absolute; left: 80px; right: 80px; top: 50%; transform: translateY(-50%); }
.title { font-size: 80px; font-weight: 900; color: #000000; text-transform: uppercase; letter-spacing: -2px; border-bottom: 8px solid #000000; padding-bottom: 20px; text-shadow: 6px 6px 0px #FF0000; }
.kicker { font-size: 24px; font-weight: 800; color: #000000; background: #FF0000; display: inline-block; padding: 8px 16px; border: 4px solid #000000; margin-bottom: 24px; text-transform: uppercase; box-shadow: 4px 4px 0px #000000; }
.sub { font-size: 28px; font-weight: 700; color: #000000; margin-top: 30px; }
.meta { position: absolute; right: 80px; bottom: 60px; font-size: 20px; font-weight: 800; color: #000000; background: #FF0000; padding: 10px 20px; border: 4px solid #000000; box-shadow: 4px 4px 0px #000000; }
""",
    section_hero_css_override="""
.slide { background: #FF0000; border: 12px solid #000000; }
.wrap { position: absolute; left: 80px; right: 80px; top: 50%; transform: translateY(-50%); }
.title { font-size: 80px; font-weight: 900; color: #FFFFFF; text-transform: uppercase; letter-spacing: -2px; text-shadow: 6px 6px 0px #000000; }
.num { position: absolute; right: 40px; top: 40px; font-size: 160px; font-weight: 900; color: #000000; line-height: 1; -webkit-text-stroke: 4px #000000; color: transparent; }
.kicker { font-size: 32px; font-weight: 800; color: #000000; margin-bottom: 20px; text-transform: uppercase; }
""",
    content_header_css_override="""
.slide { background: #FFFFFF; border: 8px solid #000000; }
.title { position: absolute; left: 60px; top: 40px; font-size: 48px; font-weight: 900; color: #000000; text-transform: uppercase; background: #FF0000; padding: 10px 20px; border: 4px solid #000000; box-shadow: 6px 6px 0px #000000; }
.rule { display: none; }
.row { position: absolute; left: 60px; right: 60px; top: 50%; transform: translateY(-50%); display: flex; gap: 40px; justify-content: center; align-items: stretch; }
.card { flex: 1; background: #FFFFFF; border: 6px solid #000000; box-shadow: 12px 12px 0px #000000; text-align: center; display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 40px; }
""",
    closing_hero_css_override="""
.slide { background: #000000; border: 12px solid #FF0000; display: flex; flex-direction: column; align-items: center; justify-content: center; }
.head { font-size: 100px; font-weight: 900; color: #FFFFFF; text-transform: uppercase; letter-spacing: -2px; text-shadow: 8px 8px 0px #FF0000; }
.rule { width: 100%; height: 12px; background: #FF0000; margin: 40px 0; }
.chips { display: flex; gap: 30px; flex-wrap: wrap; justify-content: center; max-width: 1040px; }
.chip { background: #FFFFFF; color: #000000; font-size: 28px; font-weight: 800; padding: 20px 40px; border: 6px solid #FF0000; box-shadow: 8px 8px 0px #FF0000; text-transform: uppercase; }
""",
    accent_color="#FF0000",
    background_color="#FFFFFF",
    text_color="#000000",
    heading_font="Impact",
    body_font="Courier New"
)
register_theme(neobrutalism)

# 2. Dark Academia
dark_academia = PptCreativeTheme(
    name="dark_academia",
    display_name="Dark Academia",
    category="modern_global",
    description="Scholarly parchment & serif",
    mood_hint="Write with scholarly, reflective tone. Use formal language.",
    title_hero_css_override="""
.slide { background: linear-gradient(135deg, #1C140D 0%, #2C1810 100%); }
.wrap { position: absolute; left: 100px; right: 100px; top: 50%; transform: translateY(-50%); text-align: center; }
.title { font-size: 72px; font-weight: 400; color: #E8DCC2; font-family: "Georgia", serif; letter-spacing: 2px; }
.kicker { font-size: 18px; font-weight: 300; color: #A68B5C; text-transform: uppercase; letter-spacing: 8px; margin-bottom: 30px; }
.sub { font-size: 26px; font-weight: 300; color: #C9A96E; font-style: italic; margin-top: 30px; font-family: "Georgia", serif; }
.rule { width: 80px; height: 1px; background: #A68B5C; margin: 40px auto; }
.meta { position: absolute; left: 0; right: 0; bottom: 60px; text-align: center; font-size: 16px; color: #8C7355; letter-spacing: 2px; text-transform: uppercase; }
""",
    section_hero_css_override="""
.slide { background: #2C1810; }
.wrap { position: absolute; left: 120px; right: 120px; top: 50%; transform: translateY(-50%); text-align: center; border: 1px solid #5A432D; padding: 80px; }
.title { font-size: 64px; font-weight: 400; color: #E8DCC2; font-family: "Georgia", serif; }
.num { display: none; }
.kicker { font-size: 18px; font-weight: 300; color: #A68B5C; text-transform: uppercase; letter-spacing: 10px; margin-bottom: 30px; }
""",
    content_header_css_override="""
.slide { background: #E8DCC2; }
.title { position: absolute; left: 80px; top: 50px; font-size: 42px; font-weight: 400; color: #2C1810; font-family: "Georgia", serif; }
.rule { position: absolute; left: 80px; top: 110px; width: 120px; height: 2px; background: #A68B5C; }
.row { position: absolute; left: 80px; right: 80px; top: 54%; transform: translateY(-50%); display: flex; gap: 30px; justify-content: center; align-items: stretch; }
.card { flex: 1; background: #DFD1B4; border: 1px solid #C9A96E; text-align: center; display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 40px; }
""",
    closing_hero_css_override="""
.slide { background: #1C140D; display: flex; flex-direction: column; align-items: center; justify-content: center; border: 12px solid #2C1810; }
.head { font-size: 80px; font-weight: 400; color: #E8DCC2; font-family: "Georgia", serif; }
.rule { width: 120px; height: 1px; background: #A68B5C; margin: 40px 0; }
.chips { display: flex; gap: 20px; flex-wrap: wrap; justify-content: center; max-width: 1040px; }
.chip { background: transparent; border: 1px solid #A68B5C; color: #C9A96E; font-size: 20px; font-weight: 300; padding: 12px 30px; font-family: "Georgia", serif; }
""",
    accent_color="#C9A96E",
    background_color="#E8DCC2",
    text_color="#2C1810",
    heading_font="Georgia",
    body_font="Georgia"
)
register_theme(dark_academia)

# 3. Blueprint  
blueprint = PptCreativeTheme(
    name="blueprint",
    display_name="Blueprint",
    category="modern_global",
    description="Engineering technical drawing aesthetic",
    mood_hint="Write precisely. Use technical language. Enumerate with accuracy.",
    title_hero_css_override="""
.slide {
    background: #0a1628;
    background-image:
        linear-gradient(rgba(74,144,217,0.12) 1px, transparent 1px),
        linear-gradient(90deg, rgba(74,144,217,0.12) 1px, transparent 1px),
        linear-gradient(rgba(74,144,217,0.06) 1px, transparent 1px),
        linear-gradient(90deg, rgba(74,144,217,0.06) 1px, transparent 1px);
    background-size: 80px 80px, 80px 80px, 16px 16px, 16px 16px;
    overflow: hidden;
    font-family: 'Courier New', monospace;
}
/* Corner title-block brackets */
.slide::before {
    content: '';
    position: absolute;
    top: 24px; left: 24px;
    width: 120px; height: 80px;
    border-top: 2px solid rgba(74,144,217,0.9);
    border-left: 2px solid rgba(74,144,217,0.9);
}
.slide::after {
    content: '';
    position: absolute;
    bottom: 24px; right: 24px;
    width: 120px; height: 80px;
    border-bottom: 2px solid rgba(74,144,217,0.9);
    border-right: 2px solid rgba(74,144,217,0.9);
}
/* Technical schematic drawing — right side panel */
.bp-schematic {
    position: absolute;
    right: 0; top: 0; bottom: 0;
    width: 420px;
    overflow: hidden;
    opacity: 0.35;
}
.bp-schematic svg { width: 100%; height: 100%; }
/* Content panel */
.wrap {
    position: absolute;
    left: 80px;
    right: 460px;
    top: 50%;
    transform: translateY(-50%);
    padding: 40px 50px;
    border: 1.5px solid rgba(74,144,217,0.7);
    background: rgba(10,22,40,0.75);
}
.wrap::before {
    content: 'TECHNICAL SPECIFICATION';
    position: absolute;
    top: -12px; left: 20px;
    background: #0a1628;
    padding: 0 10px;
    font-size: 11px;
    color: rgba(74,144,217,0.8);
    letter-spacing: 3px;
}
.kicker { font-size: 11px; font-weight: 700; color: #4A90D9; letter-spacing: 5px; margin-bottom: 20px; text-transform: uppercase; }
.title { font-size: 52px; font-weight: 300; color: #FFFFFF; line-height: 1.1; letter-spacing: -0.5px; }
.title strong { color: #4A90D9; font-weight: 400; }
.rule { width: 100%; height: 1px; background: linear-gradient(90deg, #4A90D9 60%, transparent); margin: 24px 0; }
.sub { font-size: 18px; font-weight: 400; color: #A0C4FF; line-height: 1.5; }
/* Dimension ticks on wrap */
.dim-h { position: absolute; left: -24px; top: 50%; transform: translateY(-50%); height: 60%; border-left: 1px dashed rgba(74,144,217,0.5); }
.dim-h::before { content: ''; position: absolute; top: 0; left: -4px; width: 8px; border-top: 1px solid rgba(74,144,217,0.8); }
.dim-h::after  { content: ''; position: absolute; bottom: 0; left: -4px; width: 8px; border-bottom: 1px solid rgba(74,144,217,0.8); }
.meta { position: absolute; right: 30px; bottom: 20px; font-size: 10px; color: rgba(74,144,217,0.7); letter-spacing: 2px; }
/* Revision table bottom-right */
.rev-table { position: absolute; bottom: 20px; left: 80px; border: 1px solid rgba(74,144,217,0.4); font-size: 10px; color: rgba(74,144,217,0.7); }
.rev-table td { padding: 3px 10px; border: 1px solid rgba(74,144,217,0.2); }
""",
    section_hero_css_override="""
.slide {
    background: #0a1628;
    background-image:
        linear-gradient(rgba(74,144,217,0.12) 1px, transparent 1px),
        linear-gradient(90deg, rgba(74,144,217,0.12) 1px, transparent 1px);
    background-size: 80px 80px, 80px 80px;
    overflow: hidden;
    font-family: 'Courier New', monospace;
}
.slide::before { content: ''; position: absolute; top: 24px; left: 24px; width: 80px; height: 60px; border-top: 2px solid rgba(74,144,217,0.9); border-left: 2px solid rgba(74,144,217,0.9); }
.slide::after  { content: ''; position: absolute; bottom: 24px; right: 24px; width: 80px; height: 60px; border-bottom: 2px solid rgba(74,144,217,0.9); border-right: 2px solid rgba(74,144,217,0.9); }
.bp-section-geo { position: absolute; right: 100px; top: 50%; transform: translateY(-50%); width: 300px; height: 300px; opacity: 0.18; }
.bp-section-geo svg { width: 100%; height: 100%; }
.num { position: absolute; right: 80px; bottom: 40px; font-size: 160px; font-weight: 100; color: rgba(74,144,217,0.08); letter-spacing: -10px; }
.wrap { position: absolute; left: 80px; right: 460px; top: 50%; transform: translateY(-50%); border-left: 4px solid #4A90D9; padding-left: 40px; }
.kicker { font-size: 11px; font-weight: 700; color: #4A90D9; letter-spacing: 5px; margin-bottom: 16px; text-transform: uppercase; }
.title { font-size: 56px; font-weight: 300; color: #FFFFFF; line-height: 1.1; }
""",
    content_header_css_override="""
.slide {
    background: #0d1f38;
    background-image:
        linear-gradient(rgba(74,144,217,0.08) 1px, transparent 1px),
        linear-gradient(90deg, rgba(74,144,217,0.08) 1px, transparent 1px);
    background-size: 40px 40px, 40px 40px;
    overflow: hidden;
    font-family: 'Courier New', monospace;
}
/* Top header bar */
.bp-header { position: absolute; top: 0; left: 0; right: 0; height: 50px; border-bottom: 1px solid rgba(74,144,217,0.4); display: flex; align-items: center; padding: 0 30px; gap: 20px; }
.bp-header::before { content: ''; width: 12px; height: 12px; border: 1.5px solid #4A90D9; display: inline-block; }
.bp-header::after { content: ''; flex: 1; height: 1px; background: linear-gradient(90deg, rgba(74,144,217,0.4) 0%, transparent 100%); }
/* Title */
.title { position: absolute; left: 58px; top: 12px; font-size: 22px; font-weight: 400; color: #FFFFFF; letter-spacing: 1px; }
/* Rule line */
.rule { position: absolute; left: 30px; top: 50px; width: calc(100% - 60px); height: 1px; background: rgba(74,144,217,0.3); }
/* Side accent */
.bp-side { position: absolute; top: 50px; left: 0; bottom: 0; width: 6px; background: linear-gradient(180deg, #4A90D9 0%, rgba(74,144,217,0.1) 100%); }
.row { position: absolute; left: 30px; right: 30px; top: 54%; transform: translateY(-50%); display: flex; gap: 20px; justify-content: center; align-items: stretch; }
.card { flex: 1; background: rgba(10,22,40,0.85); border: 1px solid rgba(74,144,217,0.5); text-align: center; display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 24px 20px; color: #FFFFFF; font-family: 'Courier New', monospace; position: relative; }
.card::before { content: attr(data-label); position: absolute; top: -9px; left: 12px; background: #0d1f38; padding: 0 8px; font-size: 9px; color: #4A90D9; letter-spacing: 2px; text-transform: uppercase; }
/* Bottom bar */
.bp-footer { position: absolute; bottom: 0; left: 0; right: 0; height: 28px; border-top: 1px solid rgba(74,144,217,0.25); display: flex; align-items: center; padding: 0 16px; font-size: 9px; color: rgba(74,144,217,0.5); letter-spacing: 2px; gap: 20px; }
""",
    closing_hero_css_override="""
.slide {
    background: #0a1628;
    background-image:
        linear-gradient(rgba(74,144,217,0.1) 1px, transparent 1px),
        linear-gradient(90deg, rgba(74,144,217,0.1) 1px, transparent 1px),
        linear-gradient(rgba(74,144,217,0.04) 1px, transparent 1px),
        linear-gradient(90deg, rgba(74,144,217,0.04) 1px, transparent 1px);
    background-size: 80px 80px, 80px 80px, 16px 16px, 16px 16px;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    overflow: hidden;
    font-family: 'Courier New', monospace;
}
.slide::before { content: ''; position: absolute; top: 24px; left: 24px; width: 120px; height: 80px; border-top: 2px solid rgba(74,144,217,0.9); border-left: 2px solid rgba(74,144,217,0.9); }
.slide::after  { content: ''; position: absolute; bottom: 24px; right: 24px; width: 120px; height: 80px; border-bottom: 2px solid rgba(74,144,217,0.9); border-right: 2px solid rgba(74,144,217,0.9); }
.bp-circle { position: absolute; top: 50%; left: 50%; transform: translate(-50%, -50%); width: 500px; height: 500px; border: 1px dashed rgba(74,144,217,0.2); border-radius: 50%; }
.bp-circle2 { position: absolute; top: 50%; left: 50%; transform: translate(-50%, -50%); width: 350px; height: 350px; border: 1px solid rgba(74,144,217,0.15); border-radius: 50%; }
.head { font-size: 72px; font-weight: 200; color: #FFFFFF; letter-spacing: 4px; text-transform: uppercase; border: 2px solid rgba(74,144,217,0.8); padding: 30px 70px; background: rgba(10,22,40,0.9); position: relative; z-index: 2; }
.head::after { content: 'END OF DOCUMENT'; position: absolute; bottom: -10px; left: 50%; transform: translateX(-50%); background: #0a1628; padding: 0 14px; font-size: 10px; color: rgba(74,144,217,0.6); letter-spacing: 4px; white-space: nowrap; }
.rule { display: none; }
.chips { display: flex; gap: 16px; flex-wrap: wrap; justify-content: center; max-width: 900px; margin-top: 50px; position: relative; z-index: 2; }
.chip { background: rgba(74,144,217,0.08); border: 1px dashed rgba(74,144,217,0.5); color: #A0C4FF; font-size: 14px; padding: 10px 24px; letter-spacing: 1px; }
""",
    accent_color="#4A90D9",
    background_color="#0a1628",
    text_color="#FFFFFF",
    heading_font="Courier New",
    body_font="Courier New"
)
register_theme(blueprint)

# 4. Glassmorphism
glassmorphism = PptCreativeTheme(
    name="glassmorphism",
    display_name="Glassmorphism",
    category="modern_global",
    description="Frosted glass, soft light",
    mood_hint="Write cleanly and smoothly. Focus on clarity and modern aesthetics.",
    title_hero_css_override="""
.slide { background: linear-gradient(135deg, #1A1A2E 0%, #16213E 100%); overflow: hidden; }
.slide::before { content: ''; position: absolute; width: 600px; height: 600px; background: #0F3460; border-radius: 50%; filter: blur(100px); top: -200px; left: -200px; }
.slide::after { content: ''; position: absolute; width: 500px; height: 500px; background: #E94560; border-radius: 50%; filter: blur(120px); bottom: -100px; right: -150px; }
.wrap { position: absolute; left: 100px; right: 100px; top: 50%; transform: translateY(-50%); background: linear-gradient(135deg, rgba(255, 255, 255, 0.15), rgba(255, 255, 255, 0.05)); backdrop-filter: blur(40px); -webkit-backdrop-filter: blur(40px); border: 1px solid rgba(255, 255, 255, 0.3); border-top: 1px solid rgba(255, 255, 255, 0.5); border-left: 1px solid rgba(255, 255, 255, 0.5); border-radius: 30px; padding: 80px; box-shadow: 0 30px 60px rgba(0,0,0,0.5), inset 0 0 20px rgba(255, 255, 255, 0.2); z-index: 10; }
.title { font-size: 72px; font-weight: 700; color: #FFFFFF; font-family: 'Segoe UI', sans-serif; letter-spacing: -1px; }
.kicker { font-size: 18px; font-weight: 600; color: #E94560; letter-spacing: 6px; margin-bottom: 20px; text-transform: uppercase; }
.sub { font-size: 28px; font-weight: 300; color: rgba(255, 255, 255, 0.8); margin-top: 20px; }
.rule { width: 60px; height: 4px; background: #E94560; margin: 30px 0; border-radius: 2px; }
.meta { position: absolute; right: 100px; bottom: 40px; font-size: 16px; color: rgba(255, 255, 255, 0.5); z-index: 10; }
""",
    section_hero_css_override="""
.slide { background: linear-gradient(135deg, #1A1A2E 0%, #16213E 100%); overflow: hidden; }
.slide::before { content: ''; position: absolute; width: 800px; height: 800px; background: #E94560; border-radius: 50%; filter: blur(150px); top: 50%; left: 50%; transform: translate(-50%, -50%); opacity: 0.3; }
.wrap { position: absolute; left: 120px; right: 120px; top: 50%; transform: translateY(-50%); background: linear-gradient(135deg, rgba(255, 255, 255, 0.15), rgba(255, 255, 255, 0.05)); backdrop-filter: blur(40px); -webkit-backdrop-filter: blur(40px); border: 1px solid rgba(255, 255, 255, 0.3); border-top: 1px solid rgba(255, 255, 255, 0.5); border-left: 1px solid rgba(255, 255, 255, 0.5); border-radius: 30px; padding: 60px; z-index: 10; text-align: center; box-shadow: 0 20px 40px rgba(0,0,0,0.4); }
.title { font-size: 64px; font-weight: 700; color: #FFFFFF; }
.num { display: none; }
.kicker { font-size: 20px; font-weight: 600; color: #E94560; letter-spacing: 4px; margin-bottom: 20px; text-transform: uppercase; }
""",
    content_header_css_override="""
.slide { background: #16213E; }
.slide::before { content: ''; position: absolute; width: 400px; height: 400px; background: #0F3460; border-radius: 50%; filter: blur(80px); top: -100px; left: -100px; opacity: 0.5; }
.title { position: absolute; left: 60px; top: 50px; font-size: 44px; font-weight: 700; color: #FFFFFF; z-index: 10; }
.rule { position: absolute; left: 60px; top: 110px; width: 80px; height: 4px; background: #E94560; border-radius: 2px; z-index: 10; }
.row { position: absolute; left: 60px; right: 60px; top: 54%; transform: translateY(-50%); display: flex; gap: 30px; justify-content: center; align-items: stretch; z-index: 10; }
.card { flex: 1; background: linear-gradient(135deg, rgba(255, 255, 255, 0.15), rgba(255, 255, 255, 0.05)); backdrop-filter: blur(30px); -webkit-backdrop-filter: blur(30px); border: 1px solid rgba(255, 255, 255, 0.2); border-top: 1px solid rgba(255, 255, 255, 0.4); border-left: 1px solid rgba(255, 255, 255, 0.4); border-radius: 20px; text-align: center; display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 30px; color: #FFFFFF; box-shadow: 0 15px 30px rgba(0,0,0,0.3); }
""",
    closing_hero_css_override="""
.slide { background: linear-gradient(135deg, #1A1A2E 0%, #16213E 100%); display: flex; flex-direction: column; align-items: center; justify-content: center; overflow: hidden; }
.slide::before { content: ''; position: absolute; width: 600px; height: 600px; background: #E94560; border-radius: 50%; filter: blur(120px); top: 50%; left: 50%; transform: translate(-50%, -50%); opacity: 0.4; }
.head { font-size: 90px; font-weight: 700; color: #FFFFFF; z-index: 10; background: linear-gradient(135deg, rgba(255, 255, 255, 0.15), rgba(255, 255, 255, 0.05)); backdrop-filter: blur(40px); -webkit-backdrop-filter: blur(40px); border: 1px solid rgba(255, 255, 255, 0.3); border-top: 1px solid rgba(255, 255, 255, 0.5); border-left: 1px solid rgba(255, 255, 255, 0.5); border-radius: 40px; padding: 40px 80px; box-shadow: 0 30px 60px rgba(0,0,0,0.4); }
.rule { display: none; }
.chips { display: flex; gap: 20px; flex-wrap: wrap; justify-content: center; max-width: 1040px; margin-top: 40px; z-index: 10; }
.chip { background: rgba(255, 255, 255, 0.1); backdrop-filter: blur(10px); border: 1px solid rgba(255, 255, 255, 0.2); color: #FFFFFF; font-size: 20px; font-weight: 500; padding: 15px 30px; border-radius: 30px; }
""",
    accent_color="#E94560",
    background_color="#1A1A2E",
    text_color="#FFFFFF",
    heading_font="Segoe UI",
    body_font="Segoe UI"
)
register_theme(glassmorphism)

# 5. Art Deco
art_deco = PptCreativeTheme(
    name="art_deco",
    display_name="Art Deco",
    category="modern_global",
    description="Gold geometry, 1920s glamour",
    mood_hint="Write with glamorous elegance and sharp structure.",
    title_hero_css_override="""
.slide { background: #0B0B0B; border: 4px solid #C5A028; padding: 10px; }
.slide::before { content: ''; position: absolute; top: 10px; left: 10px; right: 10px; bottom: 10px; border: 2px solid #C5A028; }
.wrap { position: absolute; left: 100px; right: 100px; top: 50%; transform: translateY(-50%); text-align: center; }
.title { font-size: 80px; font-weight: 400; color: #C5A028; font-family: "Trebuchet MS", sans-serif; text-transform: uppercase; letter-spacing: 4px; }
.kicker { font-size: 16px; font-weight: 600; color: #FFFFFF; text-transform: uppercase; letter-spacing: 8px; margin-bottom: 30px; }
.sub { font-size: 24px; font-weight: 300; color: #FFFFFF; margin-top: 30px; letter-spacing: 2px; }
.rule { width: 120px; height: 2px; background: #C5A028; margin: 40px auto; position: relative; }
.rule::before, .rule::after { content: ''; position: absolute; width: 8px; height: 8px; background: #0B0B0B; border: 2px solid #C5A028; top: -4px; transform: rotate(45deg); }
.rule::before { left: -10px; }
.rule::after { right: -10px; }
.meta { position: absolute; left: 0; right: 0; bottom: 40px; text-align: center; font-size: 14px; color: #C5A028; text-transform: uppercase; letter-spacing: 4px; }
""",
    section_hero_css_override="""
.slide { background: #0B0B0B; border: 2px solid #C5A028; }
.wrap { position: absolute; left: 120px; right: 120px; top: 50%; transform: translateY(-50%); text-align: center; border-top: 4px solid #C5A028; border-bottom: 4px solid #C5A028; padding: 60px 0; }
.title { font-size: 64px; font-weight: 400; color: #C5A028; font-family: "Trebuchet MS", sans-serif; text-transform: uppercase; letter-spacing: 4px; }
.num { display: none; }
.kicker { font-size: 18px; font-weight: 600; color: #FFFFFF; text-transform: uppercase; letter-spacing: 6px; margin-bottom: 20px; }
""",
    content_header_css_override="""
.slide { background: #111111; border: 1px solid #C5A028; }
.title { position: absolute; left: 60px; top: 40px; font-size: 36px; font-weight: 400; color: #C5A028; font-family: "Trebuchet MS", sans-serif; text-transform: uppercase; letter-spacing: 2px; }
.rule { position: absolute; left: 60px; top: 100px; width: calc(100% - 120px); height: 1px; background: #C5A028; }
.row { position: absolute; left: 60px; right: 60px; top: 54%; transform: translateY(-50%); display: flex; gap: 30px; justify-content: center; align-items: stretch; }
.card { flex: 1; background: #0B0B0B; border: 2px solid #C5A028; text-align: center; display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 30px; color: #FFFFFF; }
""",
    closing_hero_css_override="""
.slide { background: #0B0B0B; display: flex; flex-direction: column; align-items: center; justify-content: center; border: 4px solid #C5A028; }
.head { font-size: 90px; font-weight: 400; color: #C5A028; font-family: "Trebuchet MS", sans-serif; text-transform: uppercase; letter-spacing: 6px; }
.rule { width: 200px; height: 2px; background: #C5A028; margin: 50px 0; position: relative; }
.rule::before { content: ''; position: absolute; width: 16px; height: 16px; background: #0B0B0B; border: 2px solid #C5A028; top: -8px; left: 50%; transform: translateX(-50%) rotate(45deg); }
.chips { display: flex; gap: 20px; flex-wrap: wrap; justify-content: center; max-width: 1040px; }
.chip { background: transparent; border: 1px solid #C5A028; color: #FFFFFF; font-size: 18px; font-weight: 400; padding: 12px 24px; text-transform: uppercase; letter-spacing: 2px; }
""",
    accent_color="#C5A028",
    background_color="#0B0B0B",
    text_color="#FFFFFF",
    heading_font="Trebuchet MS",
    body_font="Trebuchet MS"
)
register_theme(art_deco)

# 6. Swiss Style
swiss_style = PptCreativeTheme(
    name="swiss_style",
    display_name="Swiss Style",
    category="modern_global",
    description="Rational grid, Helvetica",
    mood_hint="Write concisely, objectively, and logically. Emphasize clarity.",
    title_hero_css_override="""
.slide { background: #F4F4F4; }
.wrap { position: absolute; left: 80px; right: 80px; top: 120px; }
.title { font-size: 96px; font-weight: 700; color: #111111; font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif; line-height: 1.0; letter-spacing: -2px; }
.kicker { font-size: 24px; font-weight: 500; color: #E3000F; font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif; margin-bottom: 20px; }
.sub { font-size: 32px; font-weight: 400; color: #555555; font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif; margin-top: 40px; max-width: 800px; }
.rule { display: none; }
.meta { position: absolute; left: 80px; bottom: 80px; font-size: 18px; color: #111111; font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif; font-weight: 500; }
""",
    section_hero_css_override="""
.slide { background: #E3000F; }
.wrap { position: absolute; left: 80px; right: 80px; bottom: 80px; }
.title { font-size: 80px; font-weight: 700; color: #FFFFFF; font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif; line-height: 1.0; letter-spacing: -1px; max-width: 900px; }
.num { position: absolute; right: 80px; top: 80px; font-size: 120px; font-weight: 700; color: #FFFFFF; line-height: 1; font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif; }
.kicker { display: none; }
""",
    content_header_css_override="""
.slide { background: #FFFFFF; }
.title { position: absolute; left: 80px; top: 60px; font-size: 48px; font-weight: 700; color: #111111; font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif; letter-spacing: -1px; }
.rule { display: none; }
.row { position: absolute; left: 80px; right: 80px; top: 54%; transform: translateY(-50%); display: flex; gap: 40px; justify-content: flex-start; align-items: stretch; }
.card { flex: 1; background: #F4F4F4; text-align: left; display: flex; flex-direction: column; align-items: flex-start; justify-content: center; padding: 40px; color: #111111; }
""",
    closing_hero_css_override="""
.slide { background: #111111; position: relative; }
.head { position: absolute; left: 80px; top: 120px; font-size: 120px; font-weight: 700; color: #FFFFFF; font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif; letter-spacing: -3px; }
.rule { display: none; }
.chips { position: absolute; left: 80px; bottom: 120px; display: flex; gap: 20px; flex-wrap: wrap; justify-content: flex-start; max-width: 1040px; }
.chip { background: #E3000F; color: #FFFFFF; font-size: 24px; font-weight: 500; padding: 15px 30px; font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif; }
""",
    accent_color="#E3000F",
    background_color="#FFFFFF",
    text_color="#111111",
    heading_font="Helvetica Neue",
    body_font="Helvetica Neue"
)
register_theme(swiss_style)

# 7. Memphis
memphis = PptCreativeTheme(
    name="memphis",
    display_name="Memphis",
    category="modern_global",
    description="Playful squiggles & dots",
    mood_hint="Write with energetic, playful, and vibrant tone.",
    title_hero_css_override="""
.slide { background: #FFFDE7; overflow: hidden; }
.slide::before { content: ''; position: absolute; width: 200px; height: 200px; border: 15px solid #FF6B6B; border-radius: 50%; top: -50px; right: 100px; }
.slide::after { content: ''; position: absolute; width: 150px; height: 150px; background: #4ECDC4; bottom: 50px; left: -50px; transform: rotate(45deg); }
.wrap { position: absolute; left: 100px; right: 100px; top: 50%; transform: translateY(-50%); z-index: 10; }
.title { font-size: 80px; font-weight: 900; color: #2C3E50; letter-spacing: -2px; text-shadow: 4px 4px 0px #FFE66D; }
.kicker { font-size: 22px; font-weight: 800; color: #FFFFFF; background: #1A535C; display: inline-block; padding: 8px 16px; margin-bottom: 20px; border-radius: 20px; text-transform: uppercase; }
.sub { font-size: 28px; font-weight: 700; color: #FF6B6B; margin-top: 20px; }
.rule { width: 100px; height: 15px; background: #4ECDC4; border-radius: 10px; margin: 30px 0; }
.meta { position: absolute; right: 80px; bottom: 40px; font-size: 18px; font-weight: 700; color: #1A535C; }
""",
    section_hero_css_override="""
.slide { background: #FF6B6B; overflow: hidden; }
.slide::before { content: ''; position: absolute; width: 100%; height: 100%; background-image: radial-gradient(#FFE66D 20%, transparent 20%); background-size: 30px 30px; opacity: 0.5; }
.wrap { position: absolute; left: 100px; right: 100px; top: 50%; transform: translateY(-50%); text-align: center; z-index: 10; background: #FFFFFF; padding: 60px; border: 8px solid #2C3E50; border-radius: 30px; box-shadow: 15px 15px 0px #4ECDC4; }
.title { font-size: 64px; font-weight: 900; color: #2C3E50; }
.num { display: none; }
.kicker { font-size: 24px; font-weight: 800; color: #FF6B6B; text-transform: uppercase; margin-bottom: 20px; }
""",
    content_header_css_override="""
.slide { background: #FFFDE7; }
.title { position: absolute; left: 80px; top: 40px; font-size: 44px; font-weight: 900; color: #2C3E50; background: #FFE66D; padding: 5px 20px; border-radius: 15px; }
.rule { display: none; }
.row { position: absolute; left: 80px; right: 80px; top: 54%; transform: translateY(-50%); display: flex; gap: 30px; justify-content: center; align-items: stretch; }
.card { flex: 1; background: #FFFFFF; border: 5px solid #2C3E50; border-radius: 20px; box-shadow: 8px 8px 0px #4ECDC4; text-align: center; display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 30px; }
""",
    closing_hero_css_override="""
.slide { background: #4ECDC4; display: flex; flex-direction: column; align-items: center; justify-content: center; overflow: hidden; }
.slide::before { content: ''; position: absolute; width: 300px; height: 300px; border: 20px solid #FFE66D; border-radius: 50%; top: -100px; left: -100px; }
.head { font-size: 100px; font-weight: 900; color: #FFFFFF; text-shadow: 6px 6px 0px #FF6B6B; z-index: 10; }
.rule { width: 150px; height: 15px; background: #FFE66D; border-radius: 10px; margin: 40px 0; z-index: 10; }
.chips { display: flex; gap: 20px; flex-wrap: wrap; justify-content: center; max-width: 1040px; z-index: 10; }
.chip { background: #FF6B6B; color: #FFFFFF; font-size: 22px; font-weight: 800; padding: 15px 30px; border-radius: 25px; border: 4px solid #2C3E50; box-shadow: 5px 5px 0px #2C3E50; }
""",
    accent_color="#FF6B6B",
    background_color="#FFFDE7",
    text_color="#2C3E50",
    heading_font="Comic Sans MS", # Fallback playful font
    body_font="Arial"
)
register_theme(memphis)

# 8. Synthwave
synthwave = PptCreativeTheme(
    name="synthwave",
    display_name="Synthwave",
    category="modern_global",
    description="Neon on dark, retro-future",
    mood_hint="Write with high-tech, energetic, retro-futuristic style.",
    title_hero_css_override="""
.slide { background: linear-gradient(180deg, #09090E 0%, #1F103A 100%); overflow: hidden; }
.slide::before { content: ''; position: absolute; bottom: 0; left: 0; right: 0; height: 300px; background-image: linear-gradient(90deg, #FF007F 1px, transparent 1px), linear-gradient(#FF007F 1px, transparent 1px); background-size: 40px 40px; transform: perspective(500px) rotateX(60deg); transform-origin: bottom; opacity: 0.5; }
.wrap { position: absolute; left: 100px; right: 100px; top: 40%; transform: translateY(-50%); text-align: center; z-index: 10; }
.title { font-size: 90px; font-weight: 800; color: #00F5FF; font-family: 'Segoe UI', sans-serif; text-transform: uppercase; text-shadow: 0 0 10px #00F5FF, 0 0 20px #00F5FF, 0 0 40px #00F5FF; letter-spacing: 4px; }
.kicker { font-size: 20px; font-weight: 700; color: #FF007F; letter-spacing: 8px; margin-bottom: 20px; text-transform: uppercase; text-shadow: 0 0 10px #FF007F; }
.sub { font-size: 28px; font-weight: 600; color: #FCEE0A; margin-top: 30px; text-shadow: 0 0 10px #FCEE0A; }
.rule { width: 100%; height: 4px; background: linear-gradient(90deg, transparent, #FF007F, transparent); margin: 40px 0; box-shadow: 0 0 15px #FF007F; }
.meta { position: absolute; left: 0; right: 0; bottom: 40px; text-align: center; font-size: 16px; color: #00F5FF; text-transform: uppercase; letter-spacing: 4px; z-index: 10; }
""",
    section_hero_css_override="""
.slide { background: #0A0A1F; overflow: hidden; border: 4px solid #FF007F; }
.wrap { position: absolute; left: 100px; right: 100px; top: 50%; transform: translateY(-50%); text-align: center; }
.title { font-size: 72px; font-weight: 800; color: #FCEE0A; text-transform: uppercase; text-shadow: 0 0 10px #FCEE0A, 0 0 20px #FCEE0A; }
.num { display: none; }
.kicker { font-size: 24px; font-weight: 700; color: #00F5FF; letter-spacing: 6px; margin-bottom: 20px; text-transform: uppercase; text-shadow: 0 0 10px #00F5FF; }
""",
    content_header_css_override="""
.slide { background: #0A0A1F; }
.title { position: absolute; left: 60px; top: 40px; font-size: 40px; font-weight: 800; color: #00F5FF; text-transform: uppercase; text-shadow: 0 0 10px #00F5FF; }
.rule { position: absolute; left: 60px; top: 100px; width: 150px; height: 4px; background: #FF007F; box-shadow: 0 0 10px #FF007F; }
.row { position: absolute; left: 60px; right: 60px; top: 54%; transform: translateY(-50%); display: flex; gap: 30px; justify-content: center; align-items: stretch; }
.card { flex: 1; background: #13132B; border: 2px solid #FF007F; box-shadow: 0 0 15px rgba(255, 0, 127, 0.3); text-align: center; display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 30px; color: #FFFFFF; }
""",
    closing_hero_css_override="""
.slide { background: #0A0A1F; display: flex; flex-direction: column; align-items: center; justify-content: center; }
.head { font-size: 100px; font-weight: 800; color: #FF007F; text-transform: uppercase; text-shadow: 0 0 10px #FF007F, 0 0 30px #FF007F; }
.rule { width: 300px; height: 4px; background: #00F5FF; margin: 50px 0; box-shadow: 0 0 15px #00F5FF; }
.chips { display: flex; gap: 20px; flex-wrap: wrap; justify-content: center; max-width: 1040px; }
.chip { background: transparent; border: 2px solid #FCEE0A; color: #FCEE0A; font-size: 20px; font-weight: 700; padding: 15px 30px; text-transform: uppercase; box-shadow: 0 0 10px rgba(252, 238, 10, 0.5); }
""",
    accent_color="#FF007F",
    background_color="#0A0A1F",
    text_color="#FFFFFF",
    heading_font="Segoe UI",
    body_font="Segoe UI"
)
register_theme(synthwave)

# 9. Y2K
y2k = PptCreativeTheme(
    name="y2k",
    display_name="Y2K",
    category="modern_global",
    description="Chrome, bubblegum, iridescent",
    mood_hint="Write with energetic, optimistic, and slightly retro tone.",
    title_hero_css_override="""
.slide { background: linear-gradient(135deg, #FF69B4 0%, #8A2BE2 100%); overflow: hidden; }
.slide::before { content: ''; position: absolute; width: 200%; height: 200%; top: -50%; left: -50%; background: radial-gradient(circle, rgba(255,255,255,0.4) 0%, transparent 60%); opacity: 0.6; mix-blend-mode: overlay; }
.wrap { position: absolute; left: 80px; right: 80px; top: 50%; transform: translateY(-50%); text-align: center; z-index: 10; }
.title { font-size: 85px; font-weight: 900; color: #FFFFFF; font-family: 'Verdana', sans-serif; letter-spacing: -2px; text-shadow: 3px 3px 0px #00FFFF, -3px -3px 0px #FF00FF; }
.kicker { font-size: 20px; font-weight: 700; color: #00FFFF; background: rgba(0, 0, 0, 0.3); display: inline-block; padding: 10px 20px; border-radius: 30px; margin-bottom: 25px; text-transform: uppercase; letter-spacing: 4px; }
.sub { font-size: 26px; font-weight: 700; color: #FFFFFF; margin-top: 30px; background: rgba(255, 105, 180, 0.5); display: inline-block; padding: 10px 20px; border-radius: 20px; }
.rule { display: none; }
.meta { position: absolute; right: 80px; bottom: 40px; font-size: 16px; font-weight: 700; color: #FFFFFF; background: rgba(0, 0, 0, 0.3); padding: 8px 16px; border-radius: 20px; }
""",
    section_hero_css_override="""
.slide { background: #C0C0C0; background-image: radial-gradient(circle, #FFFFFF 2px, transparent 2px); background-size: 20px 20px; }
.wrap { position: absolute; left: 100px; right: 100px; top: 50%; transform: translateY(-50%); text-align: center; background: linear-gradient(135deg, rgba(255,255,255,0.8), rgba(255,255,255,0.4)); padding: 60px; border-radius: 40px; border: 4px solid #FFFFFF; box-shadow: 0 10px 30px rgba(0,0,0,0.1); backdrop-filter: blur(10px); }
.title { font-size: 70px; font-weight: 900; color: #FF69B4; font-family: 'Verdana', sans-serif; text-shadow: 2px 2px 0px #FFFFFF; }
.num { display: none; }
.kicker { font-size: 22px; font-weight: 700; color: #8A2BE2; margin-bottom: 20px; text-transform: uppercase; letter-spacing: 4px; }
""",
    content_header_css_override="""
.slide { background: #F0F8FF; }
.title { position: absolute; left: 60px; top: 40px; font-size: 42px; font-weight: 900; color: #8A2BE2; font-family: 'Verdana', sans-serif; }
.rule { position: absolute; left: 60px; top: 100px; width: 120px; height: 8px; background: linear-gradient(90deg, #00FFFF, #FF00FF); border-radius: 4px; }
.row { position: absolute; left: 60px; right: 60px; top: 54%; transform: translateY(-50%); display: flex; gap: 30px; justify-content: center; align-items: stretch; }
.card { flex: 1; background: #FFFFFF; border-radius: 25px; border: 3px solid #E6E6FA; box-shadow: 0 8px 20px rgba(138, 43, 226, 0.1); text-align: center; display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 30px; }
""",
    closing_hero_css_override="""
.slide { background: #8A2BE2; display: flex; flex-direction: column; align-items: center; justify-content: center; }
.head { font-size: 95px; font-weight: 900; color: #FFFFFF; font-family: 'Verdana', sans-serif; text-shadow: 4px 4px 0px #00FFFF; }
.rule { width: 150px; height: 8px; background: #FF69B4; border-radius: 4px; margin: 40px 0; }
.chips { display: flex; gap: 20px; flex-wrap: wrap; justify-content: center; max-width: 1040px; }
.chip { background: #00FFFF; color: #8A2BE2; font-size: 22px; font-weight: 700; padding: 15px 30px; border-radius: 30px; font-family: 'Verdana', sans-serif; box-shadow: 0 4px 10px rgba(0,0,0,0.2); }
""",
    accent_color="#FF69B4",
    background_color="#F0F8FF",
    text_color="#333333",
    heading_font="Verdana",
    body_font="Verdana"
)
register_theme(y2k)

# 10. Kawaii
kawaii = PptCreativeTheme(
    name="kawaii",
    display_name="Kawaii",
    category="modern_global",
    description="Pastel, rounded, playful",
    mood_hint="Write with warmth and approachability. Keep language friendly.",
    title_hero_css_override="""
.slide { background: #FFF5F7; overflow: hidden; }
.slide::before { content: ''; position: absolute; width: 400px; height: 400px; background: #E6F2FF; border-radius: 50%; top: -150px; right: -100px; }
.slide::after { content: ''; position: absolute; width: 300px; height: 300px; background: #FFF0E6; border-radius: 50%; bottom: -100px; left: -100px; }
.wrap { position: absolute; left: 100px; right: 100px; top: 50%; transform: translateY(-50%); text-align: center; z-index: 10; }
.title { font-size: 75px; font-weight: 800; color: #FF9EBB; font-family: 'Quicksand', 'Segoe UI', sans-serif; letter-spacing: -1px; text-shadow: 2px 2px 0px rgba(255, 158, 187, 0.2); }
.kicker { font-size: 22px; font-weight: 700; color: #8CA6DB; background: #FFFFFF; display: inline-block; padding: 10px 25px; border-radius: 40px; margin-bottom: 25px; box-shadow: 0 5px 15px rgba(140, 166, 219, 0.15); }
.sub { font-size: 26px; font-weight: 600; color: #A0C4FF; margin-top: 30px; }
.rule { display: none; }
.meta { position: absolute; right: 100px; bottom: 40px; font-size: 18px; font-weight: 600; color: #FFB7C5; z-index: 10; }
""",
    section_hero_css_override="""
.slide { background: #E6F2FF; }
.wrap { position: absolute; left: 100px; right: 100px; top: 50%; transform: translateY(-50%); text-align: center; background: #FFFFFF; padding: 70px; border-radius: 50px; box-shadow: 0 15px 35px rgba(140, 166, 219, 0.1); }
.title { font-size: 65px; font-weight: 800; color: #8CA6DB; font-family: 'Quicksand', 'Segoe UI', sans-serif; }
.num { display: none; }
.kicker { font-size: 24px; font-weight: 700; color: #FF9EBB; margin-bottom: 20px; }
""",
    content_header_css_override="""
.slide { background: #FFF5F7; }
.title { position: absolute; left: 60px; top: 40px; font-size: 42px; font-weight: 800; color: #FF9EBB; font-family: 'Quicksand', 'Segoe UI', sans-serif; }
.rule { position: absolute; left: 60px; top: 100px; width: 100px; height: 6px; background: #8CA6DB; border-radius: 3px; }
.row { position: absolute; left: 60px; right: 60px; top: 54%; transform: translateY(-50%); display: flex; gap: 30px; justify-content: center; align-items: stretch; }
.card { flex: 1; background: #FFFFFF; border-radius: 30px; box-shadow: 0 10px 25px rgba(255, 158, 187, 0.1); text-align: center; display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 30px; }
""",
    closing_hero_css_override="""
.slide { background: #FFF0E6; display: flex; flex-direction: column; align-items: center; justify-content: center; }
.head { font-size: 90px; font-weight: 800; color: #FFB7C5; font-family: 'Quicksand', 'Segoe UI', sans-serif; text-shadow: 2px 2px 0px #FFFFFF; }
.rule { width: 120px; height: 6px; background: #8CA6DB; border-radius: 3px; margin: 40px 0; }
.chips { display: flex; gap: 20px; flex-wrap: wrap; justify-content: center; max-width: 1040px; }
.chip { background: #FFFFFF; color: #8CA6DB; font-size: 22px; font-weight: 700; padding: 15px 35px; border-radius: 40px; box-shadow: 0 5px 15px rgba(140, 166, 219, 0.15); }
""",
    accent_color="#FF9EBB",
    background_color="#FFF5F7",
    text_color="#666666",
    heading_font="Segoe UI",
    body_font="Segoe UI"
)
register_theme(kawaii)
register_theme(neobrutalism)
register_theme(dark_academia)
register_theme(blueprint)
register_theme(glassmorphism)
register_theme(art_deco)
register_theme(swiss_style)
register_theme(memphis)
register_theme(synthwave)
register_theme(y2k)
