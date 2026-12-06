"""The built-in PDF reader (pdf.js, served with the app): which documents it may open and its addresses.

The reader only opens PDFs served by the Garage itself: a document or `.manuel.zip` section of a vehicle
(`/v/<veh>/pdf?path=…`) or a PDF of the Bibliothèque (`/bibliotheque/fichier/<id>`). Any other address is refused, so
a link can never make it fetch or show something from elsewhere.
"""

import re
from urllib.parse import quote, urlencode

SOURCE = re.compile(r"^/(?:v/[^/?#]+/(?:pdf|file)\?path=[^#]+|bibliotheque/fichier/\d+(?:/section/\d+)?)$")


def valid(src: str) -> bool:
    return bool(SOURCE.match(src or "")) and ".." not in src.split("?path=", 1)[-1].split("/")


def vehicle_pdf(veh: str, rel: str) -> str:
    return f"/v/{quote(veh, safe='')}/pdf?path={quote(rel, safe='/')}"


def url(src: str, page: int | None = None, title: str = "") -> str:
    params: dict[str, str | int] = {"src": src}
    if page:
        params["page"] = page
    if title:
        params["titre"] = title
    return "/lecteur?" + urlencode(params)
