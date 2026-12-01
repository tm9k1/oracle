#!/usr/bin/env python3
"""
Generate verified, well-formatted EPUB files for:
1. Veronika Decides to Die - Paulo Coelho
2. The Good Woman of Setzuan - Bertolt Brecht
"""

import os
import re
import html
from pathlib import Path
from ebooklib import epub

BOOKS_DIR = Path("/mnt/hdd/media/books")
BOOKS_DIR.mkdir(parents=True, exist_ok=True)

CSS_STYLE = """
@namespace epub "http://www.idpf.org/2007/ops";
body {
    font-family: Georgia, "Times New Roman", serif;
    line-height: 1.5;
    margin: 5% 8%;
    color: #222;
    background-color: #fafafa;
}
h1, h2, h3 {
    text-align: center;
    font-weight: normal;
    color: #111;
    margin-top: 1.5em;
    margin-bottom: 0.8em;
}
h1 { font-size: 1.8em; }
h2 { font-size: 1.4em; }
h3 { font-size: 1.2em; font-style: italic; }
p {
    text-indent: 1.5em;
    margin-top: 0;
    margin-bottom: 0;
    text-align: justify;
}
p.first, p.no-indent {
    text-indent: 0;
}
p.center {
    text-align: center;
    text-indent: 0;
    margin: 1em 0;
}
p.character {
    font-weight: bold;
    text-indent: 0;
    margin-top: 0.8em;
    margin-bottom: 0.2em;
}
hr.divider {
    border: 0;
    height: 1px;
    background: #ccc;
    margin: 2em auto;
    width: 40%;
}
.epigraph {
    font-style: italic;
    text-align: center;
    margin: 3em auto;
    max-width: 80%;
}
.author-credit {
    text-align: right;
    font-style: normal;
    font-size: 0.9em;
    margin-top: 0.5em;
}
"""

def clean_paragraph_lines(lines):
    """Join wrapped lines into a single smooth paragraph string."""
    text = " ".join(lines)
    # fix spaces before punctuation
    text = re.sub(r'\s+([.,;:!?])', r'\1', text)
    # normalize quotes and dashes
    text = text.replace('“', '"').replace('”', '"').replace('’', "'").replace('‘', "'")
    return text.strip()


def build_veronika_epub():
    print("Building Veronika Decides to Die EPUB...")
    raw_path = Path("/tmp/veronika_extracted.txt")
    if not raw_path.exists():
        raise FileNotFoundError(f"{raw_path} not found")

    raw_text = raw_path.read_text(encoding="utf-8")
    raw_pages = raw_text.split("---PAGE---")

    book = epub.EpubBook()
    book.set_identifier("urn:isbn:9780061124266")
    book.set_title("Veronika Decides to Die")
    book.set_language("en")
    book.add_author("Paulo Coelho")

    # CSS
    nav_css = epub.EpubItem(
        uid="style_nav",
        file_name="style/main.css",
        media_type="text/css",
        content=CSS_STYLE.encode("utf-8")
    )
    book.add_item(nav_css)

    # 1. Title & Dedication Page
    title_html = epub.EpubHtml(title="Title & Dedication", file_name="title.xhtml", lang="en")
    title_html.content = f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
<head><title>Veronika Decides to Die</title><link rel="stylesheet" type="text/css" href="style/main.css"/></head>
<body>
    <div style="text-align: center; margin-top: 25%;">
        <h1>Veronika Decides to Die</h1>
        <h2>A Novel of Redemption</h2>
        <h3>Paulo Coelho</h3>
        <p class="center" style="margin-top: 3em; font-style: italic;">Translated by Margaret Jull Costa</p>
        <hr class="divider"/>
        <p class="center" style="font-size: 0.9em; color: #555;">For S. T. de L., who began to help me without my realizing it.</p>
        <div class="epigraph">
            <p>“Behold I give unto you power to tread on serpents…and nothing shall by any means hurt you.”</p>
            <p class="author-credit">— Luke 10:19</p>
        </div>
    </div>
</body>
</html>"""
    title_html.add_item(nav_css)
    book.add_item(title_html)

    # Group pages into chapters
    chapters = []
    current_chapter_pages = []
    chap_idx = 1

    # Skip front matter pages (0..2)
    novel_pages = raw_pages[3:]

    for p_idx, page in enumerate(novel_pages):
        clean_p = page.strip()
        if not clean_p:
            continue
        current_chapter_pages.append(clean_p)

        lines = [l.strip() for l in clean_p.splitlines() if l.strip()]
        # Check if page is an end-of-chapter page (short page or ends after section)
        is_short = len(lines) <= 5 and p_idx > 0
        is_last = p_idx == len(novel_pages) - 1

        if is_short or is_last or len(current_chapter_pages) >= 30:
            # Package chapter
            chap_title = f"Chapter {chap_idx}"
            chap_filename = f"chapter_{chap_idx:02d}.xhtml"
            
            paras = []
            for cp in current_chapter_pages:
                raw_paras = [p.strip() for p in cp.split("\n\n") if p.strip()]
                for rp in raw_paras:
                    plines = [l.strip() for l in rp.splitlines() if l.strip()]
                    if plines:
                        paras.append(clean_paragraph_lines(plines))

            html_paras = []
            for i, p_text in enumerate(paras):
                escaped = html.escape(p_text)
                cls = "first" if i == 0 else ""
                html_paras.append(f'<p class="{cls}">{escaped}</p>')

            chap_item = epub.EpubHtml(title=chap_title, file_name=chap_filename, lang="en")
            chap_item.content = f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
<head><title>{chap_title}</title><link rel="stylesheet" type="text/css" href="style/main.css"/></head>
<body>
    <h1>{chap_title}</h1>
    {''.join(html_paras)}
</body>
</html>"""
            chap_item.add_item(nav_css)
            book.add_item(chap_item)
            chapters.append(chap_item)

            chap_idx += 1
            current_chapter_pages = []

    # Book navigation & spine
    book.toc = [title_html] + chapters
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    book.spine = ['nav', title_html] + chapters

    out_path = BOOKS_DIR / "Veronika Decides to Die - Paulo Coelho.epub"
    epub.write_epub(str(out_path), book, {})
    print(f"Successfully generated: {out_path} ({out_path.stat().st_size:,} bytes, {len(chapters)} chapters)")


def build_szechwan_epub():
    print("Building The Good Woman of Setzuan EPUB...")
    raw_path = Path("/tmp/szechwan.txt")
    if not raw_path.exists():
        raise FileNotFoundError(f"{raw_path} not found")

    text = raw_path.read_text(encoding="utf-8")
    lines = text.splitlines()

    book = epub.EpubBook()
    book.set_identifier("urn:isbn:9780416631207")
    book.set_title("The Good Person of Szechwan")
    book.set_language("en")
    book.add_author("Bertolt Brecht")

    nav_css = epub.EpubItem(
        uid="style_nav",
        file_name="style/main.css",
        media_type="text/css",
        content=CSS_STYLE.encode("utf-8")
    )
    book.add_item(nav_css)

    # 1. Title & Characters Page
    title_html = epub.EpubHtml(title="Title & Characters", file_name="title.xhtml", lang="en")
    title_html.content = f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
<head><title>The Good Person of Szechwan</title><link rel="stylesheet" type="text/css" href="style/main.css"/></head>
<body>
    <div style="text-align: center; margin-top: 20%;">
        <h1>The Good Person of Szechwan</h1>
        <h3>(The Good Woman of Setzuan)</h3>
        <h2>Bertolt Brecht</h2>
        <p class="center" style="margin-top: 2em; font-style: italic;">Original German: Der gute Mensch von Sezuan (1938–1941)</p>
        <hr class="divider"/>
        <h2>Characters</h2>
        <p class="no-indent" style="text-align: left; margin: 1em 10%;">
            <strong>Wang</strong>, a water-seller<br/>
            <strong>Shen Teh / Shui Ta</strong><br/>
            <strong>Yang Sun</strong>, an unemployed airman<br/>
            <strong>Mrs. Yang</strong>, his mother<br/>
            <strong>Mrs. Shin</strong>, a widow<br/>
            <strong>The Family of Eight</strong><br/>
            <strong>Lin To</strong>, a carpenter<br/>
            <strong>Mrs. Mi Tzu</strong>, a property owner<br/>
            <strong>The Policeman</strong><br/>
            <strong>The Carpet-Dealer and his Wife</strong><br/>
            <strong>The Young Prostitute</strong><br/>
            <strong>Shu Fu</strong>, the barber<br/>
            <strong>The Priest</strong><br/>
            <strong>The Three Gods</strong><br/>
            <strong>Passers-by of the Prologue</strong>
        </p>
    </div>
</body>
</html>"""
    title_html.add_item(nav_css)
    book.add_item(title_html)

    # Split into sections based on PROLOGUE, SCENE, INTERLUDE, EPILOGUE
    section_patterns = [
        (r'^\s*PROLOGUE', 'Prologue'),
        (r'^\s*SCENE\s+ONE', 'Scene 1'),
        (r'^\s*SCENE\s+TWO', 'Scene 2'),
        (r'^\s*SCENE\s+THREE', 'Scene 3'),
        (r'^\s*SCENE\s+FOUR', 'Scene 4'),
        (r'^\s*SCENE\s+FIVE', 'Scene 5'),
        (r'^\s*SCENE\s+SIX', 'Scene 6'),
        (r'^\s*SCENE\s+SEVEN', 'Scene 7'),
        (r'^\s*SCENE\s+EIGHT', 'Scene 8'),
        (r'^\s*SCENE\s+NINE', 'Scene 9'),
        (r'^\s*SCENE\s+TEN', 'Scene 10'),
        (r'^\s*INTERLUDE', 'Interlude'),
        (r'^\s*EPILOGUE', 'Epilogue'),
    ]

    # Collect sections
    sections = []
    current_name = None
    current_lines = []

    interlude_count = 0
    for line in lines[190:]:
        matched_name = None
        for pat, sname in section_patterns:
            if re.match(pat, line, re.IGNORECASE):
                if sname == 'Interlude':
                    interlude_count += 1
                    matched_name = f"Interlude {interlude_count}"
                else:
                    matched_name = sname
                break

        if matched_name and matched_name != current_name:
            if current_name and current_lines:
                sections.append((current_name, current_lines))
            current_name = matched_name
            current_lines = [line]
        else:
            if current_name:
                current_lines.append(line)

    if current_name and current_lines:
        sections.append((current_name, current_lines))

    items = []
    for s_idx, (sec_name, sec_lines) in enumerate(sections, 1):
        clean_text = "\n".join(sec_lines).strip()
        # format dialog lines
        html_body = []
        paras = [p.strip() for p in clean_text.split("\n\n") if p.strip()]
        for p in paras:
            plines = [l.strip() for l in p.splitlines() if l.strip()]
            joined = clean_paragraph_lines(plines)
            if re.match(r'^[A-Z\s]{2,15}:', joined):
                # character speaking
                speaker, _, speech = joined.partition(":")
                html_body.append(f'<p class="character">{html.escape(speaker.strip())}:</p>')
                html_body.append(f'<p>{html.escape(speech.strip())}</p>')
            elif joined.startswith("—") or joined.startswith("-") or joined.startswith("("):
                html_body.append(f'<p class="center" style="font-style: italic;">{html.escape(joined)}</p>')
            else:
                html_body.append(f'<p>{html.escape(joined)}</p>')

        sec_file = f"section_{s_idx:02d}.xhtml"
        item = epub.EpubHtml(title=sec_name, file_name=sec_file, lang="en")
        item.content = f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
<head><title>{sec_name}</title><link rel="stylesheet" type="text/css" href="style/main.css"/></head>
<body>
    <h1>{sec_name}</h1>
    {''.join(html_body)}
</body>
</html>"""
        item.add_item(nav_css)
        book.add_item(item)
        items.append(item)

    book.toc = [title_html] + items
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    book.spine = ['nav', title_html] + items

    out_path = BOOKS_DIR / "The Good Woman of Setzuan - Bertolt Brecht.epub"
    epub.write_epub(str(out_path), book, {})
    print(f"Successfully generated: {out_path} ({out_path.stat().st_size:,} bytes, {len(items)} sections)")


if __name__ == "__main__":
    build_veronika_epub()
    build_szechwan_epub()
