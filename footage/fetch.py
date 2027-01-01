"""Run by .github/workflows/fetch-footage.yml on GitHub's runners.

1. footage/catalog.tsv: Chelsea-related videos on Wikimedia Commons with an allowed licence (refreshed weekly).
2. footage/requests.txt lines `name | source | start | seconds` -> footage/clips/<name>.mp4 (1080p, no audio)
   + footage/clips/<name>.txt (credit line for the description).
   source = a Commons "File:....webm" title (Commons also mirrors many CC BY YouTube videos).
Errors go to footage/errors.txt; nothing is fetched whose licence is not CC BY / CC BY-SA / CC0 / public domain.
"""
import hashlib, html, json, re, shutil, subprocess, tempfile, time, urllib.parse, urllib.request
from pathlib import Path

ROOT = Path(__file__).parent
UA = "chelsea-shorts-media footage fetcher (https://github.com/nishioo/chelsea-shorts-media)"
API = "https://commons.wikimedia.org/w/api.php"
SEARCHES = ["Chelsea F.C. filetype:video", "Chelsea FC filetype:video", "Stamford Bridge filetype:video",
            "Chelsea fans filetype:video", "Chelsea Women filetype:video", "Chelsea Champions League filetype:video",
            "Chelsea Pensioners football filetype:video", "Cobham Chelsea filetype:video"]


def api(**q):
    q.update(format="json", action="query")
    req = urllib.request.Request(API + "?" + urllib.parse.urlencode(q), headers={"User-Agent": UA})
    for i in range(5):
        try:
            return json.load(urllib.request.urlopen(req, timeout=60))
        except Exception:
            time.sleep(10 * (i + 1))
    raise RuntimeError(f"Commons API failed: {q}")


def ok(lic):
    l = lic.lower()
    return ("nc" not in l.split("-") and "nd" not in l.split("-") and "-nc" not in l and "-nd" not in l
            and (l.startswith("cc by") or l.startswith("cc-by") or "cc0" in l or "public domain" in l or l == "pd"))


def text(h):
    return html.unescape(re.sub("<[^>]+>", "", h or "")).strip()


def info(titles):
    out = {}
    for i in range(0, len(titles), 40):
        d = api(titles="|".join(titles[i:i + 40]), prop="videoinfo", viprop="url|size|extmetadata")
        for p in d["query"]["pages"].values():
            v = (p.get("videoinfo") or [None])[0]
            if v:
                m = v.get("extmetadata", {})
                out[p["title"]] = dict(url=v["url"], page=v["descriptionurl"], dur=v.get("duration") or 0, w=v.get("width"), h=v.get("height"),
                                       lic=text(m.get("LicenseShortName", {}).get("value")), by=" ".join(text(m.get("Artist", {}).get("value")).split()),
                                       desc=" ".join(text(m.get("ImageDescription", {}).get("value")).split())[:160])
    return out


def catalog():
    f = ROOT / "catalog.tsv"
    if f.exists() and time.time() - f.stat().st_mtime < 6 * 86400 and "catalog" not in (ROOT / "requests.txt").read_text():
        return
    titles = set()
    for s in SEARCHES:
        d = api(list="search", srnamespace=6, srsearch=s, srlimit=100)
        titles |= {x["title"] for x in d["query"]["search"] if re.search(r"chelsea|stamford", x["title"], re.I)
                   and not re.search(r"hospital|clinton|manning|marsden|manhattan|new york|nyc", x["title"], re.I)}
        time.sleep(2)
    rows = [(t, i) for t, i in info(sorted(titles)).items() if ok(i["lic"])]
    lines = ["title\tseconds\tsize\tlicence\tauthor\tdescription"]
    lines += [f"{t}\t{i['dur']:.0f}\t{i['w']}x{i['h']}\t{i['lic']}\t{i['by'][:60]}\t{i['desc']}" for t, i in sorted(rows)]
    f.write_text("\n".join(lines) + "\n")


def download(url, out):
    """Whole source file, once per run: seeking over HTTP gave 429s and empty clips."""
    for i in range(6):
        try:
            with urllib.request.urlopen(urllib.request.Request(url.split("?")[0], headers={"User-Agent": UA}), timeout=300) as r, open(out, "wb") as f:
                shutil.copyfileobj(r, f)
            return
        except Exception as e:
            err = e
            time.sleep(20 * (i + 1))
    raise RuntimeError(f"download failed: {err}")


def clip(src, start, secs, out):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(start), "-t", str(secs), "-i", str(src),
                    "-vf", "scale=-2:1080", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-movflags", "+faststart", str(out)],
                   check=True, timeout=900)
    if out.stat().st_size < 20000:
        raise ValueError("empty clip (start is past the end of the video?)")


def main():
    (ROOT / "clips").mkdir(exist_ok=True)
    errors = []
    try:
        catalog()
    except Exception as e:
        errors.append(f"catalog: {e}")
    reqs = []
    for ln in (ROOT / "requests.txt").read_text().splitlines():
        parts = [p.strip() for p in ln.split("|")]
        if len(parts) == 4 and not ln.startswith("#") and not (ROOT / "clips" / f"{parts[0]}.mp4").exists():
            reqs.append(parts)
    commons = info([r[1] for r in reqs if r[1].startswith("File:")]) if any(r[1].startswith("File:") for r in reqs) else {}
    tmp = Path(tempfile.mkdtemp())
    for name, src, start, secs in reqs:
        out = ROOT / "clips" / f"{name}.mp4"
        try:
            if src.startswith("File:"):
                i = commons.get(src.replace("_", " "))
                if not i:
                    raise ValueError("not found on Commons")
                if not ok(i["lic"]):
                    raise ValueError(f"licence not allowed: {i['lic']}")
                full = tmp / hashlib.md5(i["url"].encode()).hexdigest()
                if not full.exists():
                    download(i["url"], full)
                clip(full, start, secs, out)
                credit = f'"{src[5:].rsplit(".", 1)[0]}" by {i["by"] or "unknown"}, {i["lic"]}, via Wikimedia Commons ({i["page"]}) - clip, edited'
            else:
                raise ValueError("only Wikimedia Commons File: titles are supported")
            out.with_suffix(".txt").write_text(credit + "\n")
            print("ok", name)
        except Exception as e:
            out.unlink(missing_ok=True)
            errors.append(f"{name} | {src}: {e}")
    (ROOT / "errors.txt").write_text("\n".join(errors) + ("\n" if errors else ""))
    print("\n".join(errors))


if __name__ == "__main__":
    main()
