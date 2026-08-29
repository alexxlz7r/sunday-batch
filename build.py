#!/usr/bin/env python3
"""Собирает статический сайт docs/ из recipes/*.md.

Запуск:  python3 build.py
Зависимостей нет — только стандартная библиотека Python 3.9+.

Формат исходников описан в README.md.
"""

from __future__ import annotations

import html
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RECIPES_DIR = ROOT / "recipes"
TEMPLATES_DIR = ROOT / "templates"
OUT_DIR = ROOT / "docs"

INDEX_FILE = "_index.md"


class BuildError(Exception):
    """Ошибка в исходниках: сообщение показывается пользователю без трейсбека."""


# ---------------------------------------------------------------- front-matter

def split_front_matter(text: str, source: str) -> tuple[dict, str]:
    """Отделяет `---`-блок в начале файла от тела."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise BuildError(f"{source}: файл должен начинаться со строки '---'")
    for end, line in enumerate(lines[1:], 1):
        if line.strip() == "---":
            return parse_meta(lines[1:end], source), "\n".join(lines[end + 1:])
    raise BuildError(f"{source}: front-matter не закрыт строкой '---'")


def parse_meta(lines: list[str], source: str) -> dict:
    """Подмножество YAML: `ключ: значение` и списки из строк `- элемент`."""
    meta: dict = {}
    key: str | None = None
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("- "):
            if key is None:
                raise BuildError(f"{source}: элемент списка '{line}' без ключа над ним")
            if not isinstance(meta[key], list):
                raise BuildError(f"{source}: у ключа '{key}' есть и значение, и список")
            meta[key].append(line[2:].strip())
            continue
        if ":" not in line:
            raise BuildError(f"{source}: непонятная строка front-matter: {line!r}")
        key, _, value = line.partition(":")
        key = key.strip()
        meta[key] = unquote(value.strip()) or []
    return meta


def unquote(value: str) -> str:
    """Кавычки нужны только чтобы значение с двоеточием не резалось на ключ."""
    if len(value) > 1 and value[0] == value[-1] and value[0] in "'\"":
        return value[1:-1]
    return value


# ---------------------------------------------------------------- inline-разметка

CODE_RE = re.compile(r"`([^`]+)`")
BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
NUM_CELL_RE = re.compile(r"^`([^`]+)`$")


def inline(text: str) -> str:
    """`моно` и **жирный** внутри строки; всё остальное экранируется."""
    out = html.escape(text, quote=False)
    out = CODE_RE.sub(lambda m: f'<span class="mono">{m.group(1)}</span>', out)
    out = BOLD_RE.sub(lambda m: f"<b>{m.group(1)}</b>", out)
    return out


# ---------------------------------------------------------------- блочная разметка

DIRECTIVE_RE = re.compile(r"^!(note|why|when)\b\s*(.*)$")
SEPARATOR_CELL_RE = re.compile(r"^:?-{2,}:?$")


def is_block_start(s: str) -> bool:
    """Строка начинает новый блок, то есть обрывает текущий абзац."""
    return (
        not s
        or s == ":::"
        or s.startswith(("- ", "|", "~|", "## ", "### ", "::: ", "!"))
    )


def collect_paragraph(lines: list[str], i: int) -> tuple[str, int]:
    """Склеивает строки абзаца в одну — переносы в исходнике не значимы."""
    buf: list[str] = []
    while i < len(lines) and not is_block_start(lines[i].strip()):
        buf.append(lines[i].strip())
        i += 1
    return " ".join(buf), i


def collect_fence(lines: list[str], i: int, source: str) -> tuple[list[str], int]:
    j = i + 1
    while j < len(lines) and lines[j].strip() != ":::":
        j += 1
    if j >= len(lines):
        raise BuildError(f"{source}: блок '{lines[i].strip()}' не закрыт строкой ':::'")
    return lines[i + 1:j], j + 1


def collect_list(lines: list[str], i: int) -> tuple[list[str], int]:
    """Пункты `- ...`; строка с отступом продолжает предыдущий пункт."""
    items: list[str] = []
    while i < len(lines):
        raw = lines[i]
        s = raw.strip()
        if s.startswith("- "):
            items.append(s[2:].strip())
        elif items and s and raw[:1].isspace():
            items[-1] += " " + s
        else:
            break
        i += 1
    return items, i


def collect_table(lines: list[str], i: int) -> tuple[list[str], int]:
    rows: list[str] = []
    while i < len(lines) and lines[i].strip().startswith(("|", "~|")):
        rows.append(lines[i].strip())
        i += 1
    return rows, i


def split_row(line: str) -> tuple[bool, list[str]]:
    """`~` перед строкой приглушает всю строку таблицы."""
    muted = line.startswith("~")
    s = line[1:] if muted else line
    s = s.strip()
    if s.endswith("|"):
        s = s[:-1]
    return muted, [cell.strip() for cell in s[1:].split("|")]


def render_cell(text: str, tag: str, row_muted: bool) -> str:
    muted = row_muted
    if text.startswith("~"):
        muted = True
        text = text[1:].strip()
    classes: list[str] = []
    num = NUM_CELL_RE.match(text)
    if num:
        classes.append("num")
        content = html.escape(num.group(1), quote=False)
    else:
        content = inline(text)
    if muted and content:
        classes.append("muted")
    attr = f' class="{" ".join(classes)}"' if classes else ""
    return f"<{tag}{attr}>{content}</{tag}>"


def render_table(rows: list[str]) -> str:
    parsed = [split_row(r) for r in rows]
    header = None
    if len(parsed) > 1 and all(SEPARATOR_CELL_RE.match(c) for c in parsed[1][1] if c):
        header, parsed = parsed[0], parsed[2:]
    out: list[str] = ['<div class="tw"><table>']
    if header is not None:
        cells = "".join(render_cell(c, "th", header[0]) for c in header[1])
        out.append(f"<tr>{cells}</tr>")
    for muted, cells in parsed:
        out.append("<tr>" + "".join(render_cell(c, "td", muted) for c in cells) + "</tr>")
    out.append("</table></div>")
    return "\n".join(out)


def render_steps(lines: list[str], source: str) -> str:
    steps: list[tuple[str, list[str]]] = []
    for raw in lines:
        if raw.startswith("### "):
            steps.append((raw[4:].strip(), []))
        elif steps:
            steps[-1][1].append(raw)
        elif raw.strip():
            raise BuildError(f"{source}: текст в '::: steps' до первого '### '")
    if not steps:
        raise BuildError(f"{source}: пустой блок '::: steps'")
    items = []
    for num, (title, body) in enumerate(steps, 1):
        inner = render_blocks(body, source, in_step=True)
        items.append(
            f'<li><span class="n">{num}</span><div class="st">\n'
            f"<h3>{inline(title)}</h3>\n{inner}</div></li>"
        )
    return '<ol class="steps">\n' + "\n".join(items) + "\n</ol>"


def render_blocks(lines: list[str], source: str, in_step: bool = False,
                  bullet_class: str = "plain") -> str:
    out: list[str] = []
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if not s:
            i += 1
            continue

        if s == ":::":
            raise BuildError(f"{source}: лишняя закрывающая строка ':::'")

        if s.startswith("::: "):
            kind = s[4:].strip()
            inner, i = collect_fence(lines, i, source)
            if kind == "steps":
                out.append(render_steps(inner, source))
            elif kind == "herb":
                out.append(render_blocks(inner, source, in_step, "plain herb"))
            else:
                raise BuildError(f"{source}: неизвестный блок '::: {kind}'")
            continue

        directive = DIRECTIVE_RE.match(s)
        if directive:
            kind, first = directive.group(1), directive.group(2)
            rest, i = collect_paragraph(lines, i + 1)
            text = f"{first} {rest}".strip()
            if kind == "when":
                if not in_step:
                    raise BuildError(f"{source}: '!when' допустим только внутри '::: steps'")
                out.append(f'<p class="when">{inline(text)}</p>')
            else:
                css = "note why" if kind == "why" else "note"
                out.append(f'<div class="{css}"><p>{inline(text)}</p></div>')
            continue

        if s.startswith(("|", "~|")):
            rows, i = collect_table(lines, i)
            out.append(render_table(rows))
            continue

        if s.startswith("- "):
            items, i = collect_list(lines, i)
            attr = "" if in_step else f' class="{bullet_class}"'
            body = "\n".join(f"<li>{inline(item)}</li>" for item in items)
            out.append(f"<ul{attr}>\n{body}\n</ul>")
            continue

        if s.startswith("### "):
            raise BuildError(f"{source}: '### ' допустим только внутри '::: steps'")

        text, i = collect_paragraph(lines, i)
        attr = ""
        if text.startswith("~ "):
            text, attr = text[2:], ' class="muted"'
        out.append(f"<p{attr}>{inline(text)}</p>")

    return "\n".join(out) + ("\n" if out else "")


def render_body(text: str, source: str) -> str:
    """Тело файла -> цепочка <section>. Разделитель — заголовок '## '."""
    sections: list[tuple[str | None, list[str]]] = [(None, [])]
    for line in text.split("\n"):
        if line.startswith("## "):
            sections.append((line[3:].strip(), []))
        else:
            sections[-1][1].append(line)

    out = []
    for title, body in sections:
        inner = render_blocks(body, source)
        if not inner and title is None:
            continue
        heading = f"<h2>{inline(title)}</h2>\n" if title is not None else ""
        out.append(f"<section>\n{heading}{inner}</section>")
    return "\n".join(out)


# ---------------------------------------------------------------- сборка страницы

@dataclass
class Recipe:
    slug: str
    title: str
    group: str
    subtitle: str = ""
    temp: str = ""
    chips: list[str] = field(default_factory=list)
    body: str = ""

    @property
    def anchor(self) -> str:
        return f"r-{self.slug}"


def load_recipe(path: Path) -> Recipe:
    source = f"recipes/{path.name}"
    meta, body = split_front_matter(path.read_text(encoding="utf-8"), source)
    for required in ("title", "group"):
        if not meta.get(required):
            raise BuildError(f"{source}: не задан обязательный ключ '{required}'")
    chips = meta.get("chips", [])
    if isinstance(chips, str):
        raise BuildError(f"{source}: 'chips' — это список строк '- ...'")
    # 01-chicken.md -> chicken -> id="r-chicken"; префикс задаёт порядок в группе
    slug = re.sub(r"^\d+[-_]", "", path.stem)
    return Recipe(
        slug=slug,
        title=meta["title"],
        group=meta["group"],
        subtitle=meta.get("subtitle", ""),
        temp=meta.get("temp", ""),
        chips=chips,
        body=render_body(body, source),
    )


def render_card(recipe: Recipe) -> str:
    chips = [f'<span class="chip hot">{inline(recipe.temp)}</span>'] if recipe.temp else []
    chips += [f'<span class="chip">{inline(c)}</span>' for c in recipe.chips]

    summary = [f'<span class="sum-title">{inline(recipe.title)}</span>']
    if recipe.subtitle:
        summary.append(f'<span class="sum-sub">{inline(recipe.subtitle)}</span>')
    if chips:
        summary.append(f'<span class="chips">{"".join(chips)}</span>')
    summary_html = "\n        ".join(summary)

    return (
        f'  <details class="card" id="{recipe.anchor}">\n'
        f"    <summary>\n"
        f'      <span class="chev"></span>\n'
        f'      <span class="sum-main">\n'
        f"        {summary_html}\n"
        f"      </span>\n"
        f"    </summary>\n"
        f'    <div class="body">\n'
        f"{recipe.body}\n"
        f"    </div>\n"
        f"  </details>"
    )


def render_header(meta: dict) -> str:
    spec = []
    for item in meta.get("spec", []):
        term, _, value = item.partition("|")
        if not value:
            raise BuildError(f"{INDEX_FILE}: в 'spec' нужен формат 'Подпись | значение'")
        spec.append(f"<div><dt>{inline(term.strip())}</dt><dd>{inline(value.strip())}</dd></div>")

    parts = ['<header class="head">']
    parts.append(
        '  <button class="theme" type="button" aria-label="Переключить тему">'
        '<span class="theme-dot"></span></button>'
    )
    if meta.get("eyebrow"):
        parts.append(f'  <p class="eyebrow">{inline(meta["eyebrow"])}</p>')
    parts.append(f'  <h1>{inline(meta["title"])}</h1>')
    if meta.get("lede"):
        parts.append(f'  <p class="lede">{inline(meta["lede"])}</p>')
    if spec:
        parts.append('  <dl class="spec">')
        parts += [f"    {row}" for row in spec]
        parts.append("  </dl>")
    parts.append("</header>")
    return "\n".join(parts)


def render_groups(meta: dict, recipes: list[Recipe]) -> str:
    order = meta.get("groups", [])
    if not order:
        raise BuildError(f"{INDEX_FILE}: не задан список 'groups'")

    known = {r.group for r in recipes}
    unknown = known - set(order)
    if unknown:
        raise BuildError(
            f"{INDEX_FILE}: группы {sorted(unknown)} есть в рецептах, но не перечислены в 'groups'"
        )

    blocks = []
    for group in order:
        cards = [render_card(r) for r in recipes if r.group == group]
        if not cards:
            continue
        blocks.append(
            f'<div class="group">\n  <p class="group-label">{inline(group)}</p>\n'
            + "\n".join(cards)
            + "\n</div>"
        )
    return "\n".join(blocks)


def build() -> None:
    if not RECIPES_DIR.is_dir():
        raise BuildError("нет каталога recipes/")

    index_path = RECIPES_DIR / INDEX_FILE
    if not index_path.is_file():
        raise BuildError(f"нет файла recipes/{INDEX_FILE}")
    site, _ = split_front_matter(index_path.read_text(encoding="utf-8"), INDEX_FILE)
    if not site.get("title"):
        raise BuildError(f"{INDEX_FILE}: не задан 'title'")

    paths = sorted(p for p in RECIPES_DIR.glob("*.md") if not p.name.startswith("_"))
    if not paths:
        raise BuildError("в recipes/ нет ни одного рецепта")
    recipes = [load_recipe(p) for p in paths]

    duplicates = {r.anchor for r in recipes if [x.anchor for x in recipes].count(r.anchor) > 1}
    if duplicates:
        raise BuildError(f"одинаковые id у рецептов: {sorted(duplicates)}")

    page = (TEMPLATES_DIR / "page.html").read_text(encoding="utf-8")
    footer = site.get("footer", "")
    replacements = {
        "{{title}}": html.escape(site["title"], quote=True),
        "{{description}}": html.escape(site.get("lede", ""), quote=True),
        "{{header}}": render_header(site),
        "{{groups}}": render_groups(site, recipes),
        "{{footer}}": f'<p class="foot">{inline(footer)}</p>' if footer else "",
    }
    for token, value in replacements.items():
        page = page.replace(token, value)
    left = re.findall(r"\{\{\w+\}\}", page)
    if left:
        raise BuildError(f"templates/page.html: не заполнены плейсхолдеры {sorted(set(left))}")

    OUT_DIR.mkdir(exist_ok=True)
    (OUT_DIR / "index.html").write_text(page, encoding="utf-8")
    for asset in ("style.css", "app.js"):
        shutil.copyfile(TEMPLATES_DIR / asset, OUT_DIR / asset)
    # Pages по умолчанию прогоняет содержимое через Jekyll; нам этого не надо
    (OUT_DIR / ".nojekyll").write_text("", encoding="utf-8")

    print(f"docs/index.html — {len(recipes)} рецептов в {len(site.get('groups', []))} группах")


def main() -> int:
    try:
        build()
    except BuildError as exc:
        print(f"Ошибка сборки: {exc}", file=sys.stderr)
        return 1
    except FileNotFoundError as exc:
        print(f"Ошибка сборки: нет файла {exc.filename}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
