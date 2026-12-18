"""Old entry point, kept so `uv run streamlit run app/streamlit_app.py` still works.

The app is now multipage (P5-01, D70): start it with `uv run streamlit run app/Home.py`.
This file shows the home page, and the pages in app/pages/ appear in the sidebar either way.
"""

import runpy
from pathlib import Path

runpy.run_path(str(Path(__file__).with_name("Home.py")), run_name="__main__")
