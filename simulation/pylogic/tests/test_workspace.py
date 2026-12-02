"""Smoke tests for the locked workspace environment."""

import sys
from importlib.metadata import version
from pathlib import Path

import cowan_reines
import matplotlib
import numpy


def test_workspace_imports():
    """Import the workspace member and root runtime dependencies."""
    assert sys.version_info[:2] == (3, 12)
    assert cowan_reines.__file__ is not None
    assert version("cowan-reines")
    assert matplotlib.__version__
    assert numpy.__version__


def test_workspace_plot(tmp_path: Path):
    """Render a PNG without a display server."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    figure = Figure()
    FigureCanvasAgg(figure)
    figure.subplots().plot([0, 1], [0, 1])
    output = tmp_path / "smoke.png"
    figure.savefig(output)
    assert output.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
