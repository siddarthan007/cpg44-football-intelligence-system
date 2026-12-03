"""Saves every diagram of the report as its own picture in report/diagrams.

Used for the slides, the poster and the portal, so that all of them show the same
drawing as the report.   python3 export_diagrams.py
"""

import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pymupdf

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "diagrams"
TEX = shutil.which("tectonic") or str(Path.home() / "miniconda3/envs/soccer/bin/tectonic")


def main():
    OUT.mkdir(exist_ok=True)
    main_tex = (HERE / "main.tex").read_text()
    styles = main_tex[main_tex.index("\\tikzset{box"):main_tex.index("\\begin{document}")]
    text = "".join((HERE / "chapters" / f"ch{i}.tex").read_text() for i in range(1, 8))
    for fig in re.findall(r"\\begin\{figure\}.*?\\end\{figure\}", text, re.S):
        pics = re.findall(r"\\begin\{tikzpicture\}.*?\\end\{tikzpicture\}", fig, re.S)
        label = re.findall(r"\\label\{fig:([^}]*)\}", fig)
        if not pics or not label:
            continue
        doc = ("\\documentclass[border=6pt]{standalone}\\usepackage{fontspec}\\setmainfont{texgyretermes}[Extension=.otf,UprightFont=*-regular,"
               "BoldFont=*-bold,ItalicFont=*-italic,BoldItalicFont=*-bolditalic]\\usepackage{amsmath,amssymb,tikz}"
               "\\usetikzlibrary{arrows.meta,positioning,shapes.geometric,shapes.misc,shapes.multipart,fit,calc,backgrounds}" + styles
               + "\\begin{document}" + "\\quad".join(pics) + "\\end{document}")
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "d.tex"
            f.write_text(doc)
            r = subprocess.run([TEX, "--outdir", d, str(f)], capture_output=True, text=True)
            pdf = Path(d) / "d.pdf"
            if r.returncode or not pdf.is_file():
                print("failed", label[0], r.stderr[-200:])
                continue
            pymupdf.open(pdf)[0].get_pixmap(dpi=220).save(OUT / f"{label[0]}.png")
            print(label[0])


if __name__ == "__main__":
    main()
