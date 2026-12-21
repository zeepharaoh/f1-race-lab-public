"""Portfolio masthead and native Streamlit theme synchronisation."""

from base64 import b64encode
from pathlib import Path

import streamlit as st


STUDIO = Path(__file__).resolve().parent / "studio"
ART = "race"
TITLE = "F1 Race <span>Lab</span>"
DESCRIPTION = "Compare race strategies, see where drivers gained time and replay the 2026 season lap by lap."
LABEL = "Race analysis"
STYLE = STUDIO / "portfolio.css"


# Native theme switches redraw the UI without always running Python. Notify
# the plots and embedded views only when the actual colour scheme changes.
SYNC_JS = """
    export default function ({parentElement, data, setStateValue}) {
        const node = parentElement.host || parentElement;
        const background = getComputedStyle(node).getPropertyValue('--st-background-color').trim();
        if (!background) return;
        const colour = document.createElement('span');
        colour.style.color = background;
        parentElement.append(colour);
        const rgb = getComputedStyle(colour).color.match(/[0-9.]+/g);
        colour.remove();
        if (!rgb || rgb.length < 3) return;
        const mode = Number(rgb[0]) > 128 ? 'light' : 'dark';
        if (mode !== data) setStateValue('mode', mode);
    }
"""


def current_theme():
    mode = st.session_state.get("_studio_mode")
    if mode in ("light", "dark"):
        return mode
    return "dark" if st.context.theme.type == "dark" else "light"


@st.cache_data(show_spinner=False, max_entries=2)
def presentation(mode, version):
    image = b64encode((STUDIO / f"{ART}-{mode}-1088.webp").read_bytes()).decode("ascii")
    font = b64encode((STUDIO / "dm-sans.woff2").read_bytes()).decode("ascii")
    css = STYLE.read_text(encoding="utf-8")
    blend = "screen" if mode == "dark" else "multiply"
    tone = "contrast(1.23) brightness(1.05)" if mode == "dark" else "brightness(1.065) contrast(1.02)"
    return f"""
    <style>
    @font-face{{font-family:"DM Sans";src:url(data:font/woff2;base64,{font}) format("woff2");
    font-style:normal;font-weight:100 1000;font-display:swap}}
    {css}
    :root{{color-scheme:{mode}}}
    .studio-art img{{mix-blend-mode:{blend};filter:{tone}}}
    </style>
    <div class="studio-top">
      <a class="studio-brand" href="https://noahgomaa.com/" target="_blank" rel="noopener noreferrer">
        <span class="studio-mark" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i></span>Noah Gomaa
      </a>
      <a class="studio-work" href="https://noahgomaa.com/#work" target="_blank" rel="noopener noreferrer">All work <span aria-hidden="true">↗</span></a>
    </div>
    <div class="studio-hero">
      <div>
        <div class="studio-label">{LABEL}<i></i>Python / Streamlit</div>
        <h1>{TITLE}<em aria-hidden="true">.</em></h1>
        <p>{DESCRIPTION}</p>
      </div>
      <div class="studio-art"><img alt="" width="1088" height="816" src="data:image/webp;base64,{image}"></div>
    </div>
    """


def render_header():
    theme_sync = st.components.v2.component("portfolio_theme", js=SYNC_JS)
    sync = theme_sync(data=current_theme(), key="studio_theme", on_mode_change=lambda: None)
    if sync.mode in ("light", "dark"):
        st.session_state["_studio_mode"] = sync.mode
    mode = current_theme()
    files = [STYLE, STUDIO / "dm-sans.woff2", STUDIO / f"{ART}-{mode}-1088.webp"]
    st.html(presentation(mode, tuple(path.stat().st_mtime_ns for path in files)))
