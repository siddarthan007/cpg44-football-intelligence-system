"""Writes references.tex in the form the institute template asks for.

Journal and conference details come from the Crossref record of each DOI (kept in
sources/crossref.json), so no author or page number is typed by hand. Numbers
follow the order in which the chapters cite the works.

    python3 make_references.py            # uses the saved records
    python3 make_references.py --fetch    # asks Crossref again
"""

import html
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
STORE = HERE / "sources" / "crossref.json"
DOI = dict(leckey2025="10.1136/bjsports-2024-108576", cioppa2022="10.1109/cvprw56347.2022.00393", cui2023="10.1109/iccv51070.2023.00910",
           zhang2022="10.1007/978-3-031-20047-2_1", huang2024="10.1109/wacvw60836.2024.00024", luiten2020hota="10.1007/s11263-020-01375-2",
           ristani2016="10.1007/978-3-319-48881-3_2", luo2019="10.1109/cvprw.2019.00190", he2016="10.1109/cvpr.2016.90",
           akyon2022="10.1109/icip46576.2022.9897990", komorowski2020="10.5220/0008916000470056", somers2024="10.1109/cvprw63382.2024.00334",
           zhao2024="10.1109/cvpr52733.2024.01605", zhang2000="10.1109/34.888718", cuesta1997="10.1214/aos/1031833664",
           pan1985="10.1109/tbme.1985.325532", taskforce1996="10.1161/01.cir.93.5.1043", boyd2011="10.1123/ijspp.6.3.311",
           barrett2014="10.1123/ijspp.2013-0418", townshend2008="10.1249/mss.0b013e3181590bc2", frosio2009="10.1109/tim.2008.2006137",
           tanaka2001="10.1016/s0735-1097(00)01054-8", osgnach2010="10.1249/mss.0b013e3181ae5cfd", diprampero2005="10.1242/jeb.01700",
           minetti2002="10.1152/japplphysiol.01177.2001", lovdal2021="10.1123/ijspp.2020-0518", midoglu2024="10.1038/s41597-024-03386-x",
           rossi2018="10.1371/journal.pone.0201264", pilka2023="10.3390/s23031227", impellizzeri2020="10.1123/ijspp.2019-0864",
           impellizzeri2019="10.1123/ijspp.2018-0935", bowen2020="10.1136/bjsports-2018-099422", dalen2021="10.1136/bjsports-2020-103003",
           low2020="10.1007/s40279-019-01194-7", wang2024tacticai="10.1038/s41467-024-45965-x", honda2022="10.1109/cvprw56347.2022.00394",
           zheng2025="10.3390/info16050355", anzer2022="10.1007/s10618-021-00810-3", cristian1989="10.1007/bf01784024",
           teixeira2010="10.1145/1864349.1864367", kalman1960="10.1115/1.3662552", kuhn1955="10.1002/nav.3800020109",
           mahony2008="10.1109/tac.2008.923738", chen2016="10.1145/2939672.2939785", kabsch1976="10.1107/s0567739476001873",
           mohr2003="10.1080/0264041031000071182", bradley2013="10.1080/02640414.2013.796062", sun2025gta="10.1007/978-981-96-2644-1_6",
           koshkina2024="10.1109/cvprw63382.2024.00329", teixeira2025="10.3389/fspor.2025.1569155", chenlittle2019="10.1109/cvprw.2019.00305",
           sha2020="10.1109/cvpr42600.2020.01364", li2020streaming="10.1007/978-3-030-58536-5_28")
# books, standards, data sheets and pages that have no Crossref record
OTHER = dict(
    ilse2018="Ilse M., Tomczak J. M., Welling M. ``Attention-based deep multiple instance learning.'' In \\textit{Proceedings of the 35th International Conference on Machine Learning}, 2018, pp. 2127-2136.",
    spearman2018="Spearman W. ``Beyond expected goals.'' In \\textit{Proceedings of the 12th MIT Sloan Sports Analytics Conference}, 2018.",
    fernandez2018="Fern{\\'a}ndez J., Bornn L. ``Wide open spaces: a statistical technique for measuring space creation in professional soccer.'' In \\textit{Proceedings of the 12th MIT Sloan Sports Analytics Conference}, 2018.",
    grad2026="Grad {\\L}., Czajkowski K. M., Varashylau A. ``Physics-based 3D ball trajectory reconstruction from monocular soccer video: a multi-model benchmark.'' In \\textit{Proceedings of the IEEE/CVF Conference on Computer Vision and Pattern Recognition Workshops}, 2026. Internet: \\url{https://lukaszgrad.github.io/soccer-ball3d/} [Dec. 1, 2026].",
    edwards1993="Edwards S. \\textit{The Heart Rate Monitor Book}. Polar Electro Oy, 1993.",
    lovdaldata="L{\\\"o}vdal S. S., den Hartigh R. J. R., Azzopardi G. ``Replication data for: Injury prediction in competitive runners with machine learning.'' DataverseNL. Internet: \\url{https://doi.org/10.34894/UWU9PV}, 2021 [Dec. 1, 2026].",
    statsbomb="StatsBomb. ``StatsBomb open data.'' Internet: \\url{https://github.com/statsbomb/open-data} [Dec. 1, 2026].",
    ultralytics="Jocher G., Qiu J., Chaurasia A. ``Ultralytics YOLO.'' Internet: \\url{https://github.com/ultralytics/ultralytics}, 2023 [Dec. 1, 2026].",
    esp32s3="Espressif Systems. ``ESP32-S3 series datasheet.'' Internet: \\url{https://documentation.espressif.com/esp32-s3_datasheet_en.pdf} [Dec. 1, 2026].",
    mpu6050="InvenSense. ``MPU-6000 and MPU-6050 product specification, revision 3.4.'' Document PS-MPU-6000A-00, Aug. 2013.",
    ad8232="Analog Devices. ``AD8232: single-lead, heart rate monitor front end, data sheet, revision D.'' Internet: \\url{https://www.analog.com/media/en/technical-documentation/data-sheets/ad8232.pdf}, Mar. 2020 [Dec. 3, 2026].",
    neo6="u-blox. ``NEO-6 GPS modules data sheet.'' Document GPS.G6-HW-09005, 2011.",
    tps63020="Texas Instruments. ``TPS6302x high efficiency single inductor buck-boost converter.'' Internet: \\url{https://www.ti.com/lit/ds/symlink/tps63020.pdf} [Dec. 1, 2026].",
    fifaepts="FIFA. ``Electronic performance and tracking systems.'' Internet: \\url{https://inside.fifa.com/innovation/standards/epts} [Dec. 1, 2026].",
    ifab="The IFAB. ``Law 4: The players' equipment.'' Internet: \\url{https://www.theifab.com/laws/latest/the-players-equipment/} [Dec. 1, 2026].",
    webrtc="W3C. ``WebRTC: real-time communication in browsers.'' Internet: \\url{https://www.w3.org/TR/webrtc/} [Dec. 1, 2026].",
    catapultone="Catapult Sports. ``Catapult One team.'' Internet: \\url{https://us-store.catapultsports.com/products/catapult-one-team} [Dec. 2, 2026].",
    statsportsapex="STATSports. ``APEX Athlete Series.'' Internet: \\url{https://shop.statsports.com/products/apex-athlete-series} [Dec. 2, 2026].",
    futsalclip="La Vinotinto Media. ``Liga FUTVE Futsal Fem 2026: Metropolitanos vs Deportivo Lara.'' Wikimedia Commons, public domain. Internet: \\url{https://commons.wikimedia.org/wiki/File:Liga_FUTVE_Futsal_Fem_2026_-_Metropolitanos_vs_Deportivo_Lara.webm} [Dec. 3, 2026].",
)


def fetch():
    out = json.loads(STORE.read_text()) if STORE.is_file() else {}
    for key, doi in DOI.items():
        if key in out:
            continue
        for _ in range(3):
            try:
                url = "https://api.crossref.org/works/" + urllib.parse.quote(doi)
                m = json.load(urllib.request.urlopen(url, timeout=25))["message"]
                out[key] = {k: m.get(k) for k in ("author", "title", "subtitle", "container-title", "volume", "issue", "page",
                                                  "article-number", "published-print", "published", "issued", "type", "event", "DOI")}
                break
            except Exception as exc:
                last = exc
                time.sleep(2)
        else:
            print("not found", key, last)
    STORE.parent.mkdir(exist_ok=True)
    STORE.write_text(json.dumps(out, indent=1, ensure_ascii=False))
    return out


def tex(s):
    s = html.unescape(s).replace("™", "").replace("’", "'").replace("–", "-").replace("—", "-").replace("̆", "")
    for a, b in (("&", "\\&"), ("%", "\\%"), ("#", "\\#"), ("_", "\\_"), ("$k$", "k")):
        s = s.replace(a, b)
    return re.sub(r"\s+", " ", s).strip()


def authors(m):
    rows = m.get("author") or []
    out = []
    for a in rows:
        fam = a.get("family") or a.get("name") or ""
        fam = fam.title() if fam.isupper() else fam
        ini = " ".join(p[0] + "." for p in re.split(r"[\s]+", (a.get("given") or "").replace("-", " ").replace(".", ". ")) if p)
        out.append(f"{fam} {ini}".strip())
    if len(out) > 8:
        out = out[:6] + ["\\textit{et al.}"]
    return ", ".join(tex(x) for x in out)


BOOK = {"zhang2022": "Computer Vision - ECCV 2022", "ristani2016": "Computer Vision - ECCV 2016 Workshops", "sun2025gta": "Computer Vision - ACCV 2024 Workshops",
        "li2020streaming": "Computer Vision - ECCV 2020", "chen2016": None}
TITLE = {"chen2016": "XGBoost: a scalable tree boosting system", "taskforce1996": "Heart rate variability: standards of measurement, physiological interpretation, and clinical use",
         "anzer2022": "Expected passes: determining the difficulty of a pass in football (soccer) using spatio-temporal data"}
WHO = {"taskforce1996": "Task Force of the European Society of Cardiology and the North American Society of Pacing and Electrophysiology"}


def entry(key, m):
    who = WHO.get(key) or authors(m)
    title = TITLE.get(key) or tex((m.get("title") or [""])[0])
    title = title.rstrip(".")
    when = (m.get("published-print") or m.get("published") or m["issued"])["date-parts"][0][0]
    place = BOOK.get(key) or tex((m.get("container-title") or [""])[0])
    page = m.get("page") or m.get("article-number")
    pages = f", pp. {page.replace('-', '-')}" if page and "-" in page else (f", art. {page}" if page else "")
    journal = m.get("type") == "journal-article"
    if journal:
        vol = m.get("volume") or ""
        iss = f"({m['issue']})" if m.get("issue") else ""
        return f"{who if who.endswith(chr(125)) else who.rstrip(chr(46)) + chr(46)} ``{title}.'' \\textit{{{place}}}, vol. {vol}{iss}{pages}, {when}."
    return f"{who if who.endswith(chr(125)) else who.rstrip(chr(46)) + chr(46)} ``{title}.'' In \\textit{{{place}}}, {when}{pages}."


def cited():
    text = ""
    for name in ("front", ):
        text += (HERE / "frontmatter" / f"{name}.tex").read_text()
    for i in range(1, 8):
        f = HERE / "chapters" / f"ch{i}.tex"
        if f.is_file():
            text += f.read_text()
    order = []
    for group in re.findall(r"\\cite\{([^}]*)\}", text):
        for k in (x.strip() for x in group.split(",")):
            if k not in order:
                order.append(k)
    return order


def main():
    got = fetch() if "--fetch" in sys.argv or not STORE.is_file() else json.loads(STORE.read_text())
    lines = ["% written by make_references.py", "\\renewcommand{\\bibname}{}", "\\makeatletter",
             "\\renewenvironment{thebibliography}[1]{\\list{\\@biblabel{\\@arabic\\c@enumiv}}{\\settowidth\\labelwidth{\\@biblabel{#1}}\\leftmargin\\labelwidth\\advance\\leftmargin\\labelsep\\usecounter{enumiv}\\itemsep 5pt\\parsep 0pt}\\raggedright}{\\endlist}",
             "\\makeatother", "\\begin{thebibliography}{99}"]
    missing = []
    for key in cited():
        if key in got:
            lines.append(f"\\bibitem{{{key}}} {entry(key, got[key])}")
        elif key in OTHER:
            lines.append(f"\\bibitem{{{key}}} {OTHER[key]}")
        else:
            missing.append(key)
    lines.append("\\end{thebibliography}")
    (HERE / "references.tex").write_text("\n".join(lines) + "\n")
    print(len(lines) - 7, "references; missing:", missing)


if __name__ == "__main__":
    main()
