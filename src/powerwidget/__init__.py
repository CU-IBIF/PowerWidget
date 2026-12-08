"""PowerWidget: laser-power quality control for the CU-IBIF microscope QA suite.

The core is headless: :mod:`powerwidget.io` reads power files through
mappings, :mod:`powerwidget.profiles` and :mod:`powerwidget.methods` describe
the instrument and how it is measured, :mod:`powerwidget.sessions` assembles
files into measurement sessions, and :mod:`powerwidget.metrics` computes the
per-laser numbers. The CLI (:mod:`powerwidget.automation.cli`) is a thin layer
on top.
"""

from powerwidget.__about__ import __version__

__all__ = ["__version__"]
