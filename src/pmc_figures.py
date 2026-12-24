"""Read open-access JATS figures from the NCBI PMC public bucket."""
import json
import re
import time
from xml.etree import ElementTree as ET

import requests

_SEARCH = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
_BUCKET = "https://pmc-oa-opendata.s3.amazonaws.com/"


def _get(url, deadline, *, params=None, limit=2_000_000):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("PMC search budget")
    with requests.get(url, params=params, timeout=min(remaining, 6), stream=True,
                      allow_redirects=False) as response:
        if response.status_code != 200:
            raise OSError(f"PMC HTTP {response.status_code}")
        data = bytearray()
        for block in response.iter_content(65536):
            if time.monotonic() > deadline:
                raise TimeoutError("PMC download budget")
            if len(data) + len(block) > limit:
                raise ValueError("PMC response too large")
            data.extend(block)
        return bytes(data)


def _article(pmc, topic, terms, deadline, warnings):
    listing = ET.fromstring(_get(_BUCKET, deadline, params={"list-type": "2", "prefix": pmc + "."}))
    keys = {el.text for el in listing.findall(".//{*}Key") if el.text}
    versions = [int(m[1]) for k in keys if (m := re.fullmatch(rf"{pmc}\.(\d+)/{pmc}\.\1\.xml", k))]
    if not versions or listing.findtext("{*}IsTruncated") == "true":
        return
    version = f"{pmc}.{max(versions)}"
    base = _BUCKET + version + "/"
    meta = json.loads(_get(base + version + ".json", deadline))
    if (meta["pmcid"] != pmc or meta["version"] != max(versions)
            or meta["is_pmc_openaccess"] is not True or meta["is_retracted"] is not False
            or meta["license_code"] not in {"CC BY", "CC0", "CC BY-SA"}):
        return
    doc = ET.fromstring(_get(base + version + ".xml", deadline, limit=6_000_000))
    if doc.findtext("./front/article-meta/article-id[@pub-id-type='pmcid-ver']") != version:
        raise ValueError("PMC version mismatch")
    for fig in doc.findall(".//body//fig"):
        node = fig.find("caption")
        if node is None:
            continue
        caption = " ".join("".join(node.itertext()).split())
        label = fig.findtext("label", "").strip()
        if not caption or not label:
            continue
        if topic == "multi-panel figure":
            if not re.search(r"\([aA][,–-]|\([bB]\)", caption):
                continue
        elif not any(re.search(r"(?<![a-z])" + re.escape(t) + r"(?![a-z])", caption, re.I) for t in terms):
            continue
        info = dict(origin="PMC", source_id=f"{version}:{label}", title=meta["title"], doi=meta.get("doi"),
                    label=label, caption=caption[:900], license=meta["license_code"], article=base + version + ".xml")
        graphics = fig.findall(".//graphic")
        name = graphics[0].get("{http://www.w3.org/1999/xlink}href", "") if len(graphics) == 1 else ""
        if re.fullmatch(r"[a-zA-Z0-9_.-]+\.(?:png|jpe?g)", name, re.I) and version + "/" + name in keys:
            info["image_url"] = base + name
            try:
                return info, _get(base + name, deadline, limit=8_000_000)
            except (requests.RequestException, OSError, ValueError) as exc:
                warnings.append(f"{pmc} 原图下载失败（{type(exc).__name__}）。")
        warnings.append(f"{pmc} {label} 仅有可核对的图注。")
        return info, None


def find_figure(topic, terms, warnings):
    """Use only the caller's fixed public vocabulary. Never use free-form model input."""
    deadline = time.monotonic() + 18
    chart = '' if topic == "multi-panel figure" else f' AND "{topic}"'
    query = f'metabolomics[Title]{chart} AND open access[filter] NOT retracted publication[pt]'
    result = json.loads(_get(_SEARCH, deadline, params=dict(db="pmc", term=query, retmax=3,
                                                           retmode="json", sort="relevance")))
    for number in result["esearchresult"]["idlist"][:3]:
        if not re.fullmatch(r"[0-9]+", number):
            continue
        try:
            match = _article("PMC" + number, topic, terms, deadline, warnings)
            if match:
                return match
        except (OSError, ValueError, ET.ParseError, KeyError) as exc:
            warnings.append(f"PMC{number} 取图失败（{type(exc).__name__}）。")
            if time.monotonic() >= deadline:
                break
