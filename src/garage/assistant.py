"""The repair assistant: a Claude model reads a log-book record and answers with advice the user may save into it.

What is sent: the record (header and Markdown text), the vehicle's identity (`vehicule.toml`), the images of the record
the user ticks (pages set aside from the manuals, photos), and the question. Every call is preceded by an estimate and
needs the ceiling the user confirmed; the real cost is shown after the answer. Values (torques, clearances, capacities)
must come from the sources sent: the instructions tell the model to say « à vérifier dans le manuel » otherwise.

Key: ANTHROPIC_API_KEY, else `secrets.toml` of this machine (next to the settings, mode 600). Never in the Dropbox data.
"""

import base64
import io
import json
import math
import os
import re
import tomllib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import anthropic

from garage import config, workshop

CHARS_PER_TOKEN = 3.0  # French text, rounded down so the estimate errs on the high side
IMAGE_TOKENS = 1700  # an image sent at IMAGE_SIDE pixels on its long side (≈ width × height / 750)
IMAGE_SIDE = 1568
OVERHEAD_TOKENS = 900  # instructions
OUTPUT_TOKENS = 4000  # expected answer, thinking included (estimate only)
MAX_TOKENS = 16000
MAX_IMAGES = 12
FALLBACK_BETA = "server-side-fallback-2026-07-01"
CONSOLE = "https://console.anthropic.com/settings/keys"
PRICING = "https://www.anthropic.com/pricing#api"


@dataclass(frozen=True)
class Model:
    alias: str
    model_id: str
    label: str
    price_in: float  # US dollars per million tokens
    price_out: float
    note: str
    fallback: bool = True  # the API retries on another model when this one declines


MODELS = {
    "haiku": Model("haiku", "claude-haiku-5-5", "Claude Haiku 5.5", 0.10, 0.50, "rapide, très économique", False),
    "sonnet": Model("sonnet", "claude-sonnet-5-5", "Claude Sonnet 5.5", 2.00, 10.00, "bon équilibre"),
    "opus": Model("opus", "claude-opus-5-5", "Claude Opus 5.5", 4.00, 20.00, "le plus fiable pour un diagnostic"),
    "fable": Model("fable", "claude-fable-5-2", "Claude Fable 5.2", 8.00, 40.00, "le plus capable, le plus cher"),
}
DEFAULT_MODEL = "opus"

SYSTEM = """Tu es un mécanicien automobile expérimenté qui aide un particulier compétent (enseignant en électronique)
à diagnostiquer et réparer son propre véhicule. Tu reçois la fiche de l'intervention (symptômes, notes, diagnostic en
cours), l'identité du véhicule et, parfois, des pages de manuels constructeur et des photos.

Réponds en français, en Markdown, avec ces parties quand elles s'appliquent :
## Hypothèses (classées de la plus probable à la moins probable, avec ce qui les appuie)
## Vérifications à faire (dans l'ordre, du plus simple au plus long, avec l'outillage)
## Procédure conseillée
## Pièces et consommables
## Sécurité (ce qui peut blesser ou abîmer : airbag, haute pression, levage, liquides…)

Règle absolue sur les valeurs : couples de serrage, jeux, pressions, capacités, références de pièces et codes défaut
ne viennent QUE des pages fournies ; cite alors la source (titre et page visibles sur l'image). Si une valeur n'est pas
dans les sources, écris « à vérifier dans le manuel » au lieu d'avancer un chiffre. Signale ce qui est incertain et ce
qu'il faudrait comme information de plus. Sois concret et concis."""


class AssistantError(Exception):
    """A request that could not be made or answered (message in French, shown as is)."""


# ------------------------------------------------------------------------------------------------ key


def secrets_path() -> Path:
    return Path(os.environ.get("GARAGE_SECRETS") or config.config_dir() / "secrets.toml")


def api_key() -> str | None:
    if key := os.environ.get("ANTHROPIC_API_KEY"):
        return key
    try:
        return tomllib.loads(secrets_path().read_text(encoding="utf-8")).get("anthropic") or None
    except (OSError, tomllib.TOMLDecodeError):
        return None


def save_key(key: str) -> None:
    path = secrets_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(f"anthropic = {json.dumps(key.strip())}\n")
    os.replace(tmp, path)
    os.chmod(path, 0o600)


# ------------------------------------------------------------------------------------------------ cost


@dataclass
class Cost:
    model: Model
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int = 0  # billed 0.1 × the input price
    cache_write_tokens: int = 0  # billed 1.25 × the input price

    @property
    def usd(self) -> float:
        tokens_in = self.input_tokens + 0.1 * self.cache_read_tokens + 1.25 * self.cache_write_tokens
        return (tokens_in * self.model.price_in + self.output_tokens * self.model.price_out) / 1e6

    @property
    def label(self) -> str:
        return f"{self.usd:.4f} $".replace(".", ",")


def estimate(alias: str, text_chars: int, images: int) -> Cost:
    model = MODELS.get(alias, MODELS[DEFAULT_MODEL])
    tokens = math.ceil(text_chars / CHARS_PER_TOKEN) + images * IMAGE_TOKENS + OVERHEAD_TOKENS
    return Cost(model, tokens, OUTPUT_TOKENS)


# ------------------------------------------------------------------------------------------------ request


def record_images(vroot: Path, entry: workshop.Entry) -> list[str]:
    """The images of the record (pages set aside, photos), as paths relative to its folder."""
    folder = vroot / workshop.CARNET / entry.slug / "images"
    if not folder.is_dir():
        return []
    return [
        f"images/{p.name}"
        for p in sorted(folder.iterdir())
        if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".gif", ".webp"} and not p.name.startswith(".")
    ]


def image_block(path: Path) -> dict:
    """The image reduced to IMAGE_SIDE pixels on its long side (the API would do it anyway), as JPEG or PNG."""
    from PIL import Image  # imported here: only the assistant needs it

    with Image.open(path) as img:
        img.thumbnail((IMAGE_SIDE, IMAGE_SIDE))
        out = io.BytesIO()
        if path.suffix.lower() == ".png":
            img.save(out, format="PNG", optimize=True)
            media = "image/png"
        else:
            img.convert("RGB").save(out, format="JPEG", quality=85)
            media = "image/jpeg"
    data = base64.standard_b64encode(out.getvalue()).decode("ascii")
    return {"type": "image", "source": {"type": "base64", "media_type": media, "data": data}}


ADVICE = re.compile(r"^## Conseils de l'assistant — (?P<label>[^,\n]+), (?P<date>[^\n]+)$", re.MULTILINE)


def split_advice(text: str) -> tuple[str, list[dict]]:
    """The record text without the advice saved into it, and that advice: label, date, question, text."""
    found = list(ADVICE.finditer(text))
    if not found:
        return text, []
    blocks = []
    for i, match in enumerate(found):
        body = text[match.end() : found[i + 1].start() if i + 1 < len(found) else len(text)]
        question, kept = "", []
        for line in body.strip().splitlines():
            if line.startswith("> Réponse d'un modèle"):
                continue
            if line.startswith("> **Question :**"):
                question = line.split(":**", 1)[1].strip()
                continue
            kept.append(line)
        blocks.append(
            {
                "label": match["label"].strip(),
                "date": match["date"].strip(),
                "question": question,
                "text": "\n".join(kept).strip(),
            }
        )
    return text[: found[0].start()].rstrip(), blocks


def conversation_from_record(entry: workshop.Entry) -> dict | None:
    """An exchange rebuilt from the advice saved in the record, so that one can reply to it."""
    _, blocks = split_advice(entry.texte)
    if not blocks:
        return None
    alias = next((a for a, m in MODELS.items() if m.label == blocks[-1]["label"]), DEFAULT_MODEL)
    turns = []
    for block in blocks:
        question = block["question"] or "Que me conseilles-tu pour cette intervention ?"
        turns.append({"role": "user", "text": question, "date": block["date"]})
        turns.append(
            {"role": "assistant", "text": block["text"], "date": block["date"], "model": block["label"], "usd": 0.0}
        )
    return {"model": alias, "images": [], "turns": turns, "from_record": True}


def prompt_text(vehicle: dict, entry: workshop.Entry, question: str, without_advice: bool = False) -> str:
    record = split_advice(entry.texte)[0] if without_advice else entry.texte
    identity = "\n".join(f"- {k} : {v}" for k, v in vehicle.items() if k != "possede" and v) or "- (non renseignée)"
    return (
        f"# Véhicule\n{identity}\n\n"
        f"# Fiche : {entry.titre}\n- type : {entry.type}\n- date : {entry.date}\n"
        f"- kilométrage : {entry.km_label or 'non renseigné'}\n- statut : {entry.statut}\n\n"
        f"{record.strip()}\n\n# Question\n{question.strip() or 'Que me conseilles-tu pour cette intervention ?'}"
    )


def make_client(key: str) -> anthropic.Anthropic:  # replaced in tests
    return anthropic.Anthropic(api_key=key, timeout=300.0)


@dataclass
class Answer:
    text: str
    cost: Cost
    served_by: str


def ask(
    alias: str,
    vehicle: dict,
    entry: workshop.Entry,
    question: str,
    images: list[Path],
    history: list[dict] | None = None,
    without_advice: bool = False,
) -> Answer:
    """One question, or a reply in an ongoing conversation (`history`: its turns, the first one being the question
    that opened it). The images and the record always go with the first message, the later turns as plain text."""
    key = api_key()
    if not key:
        raise AssistantError("Pas de clé API Anthropic : l'indiquer dans les Réglages.")
    model = MODELS.get(alias, MODELS[DEFAULT_MODEL])
    turns = [*(history or []), {"role": "user", "text": question}]
    content = [image_block(p) for p in images[:MAX_IMAGES]]
    content.append({"type": "text", "text": prompt_text(vehicle, entry, turns[0]["text"], without_advice)})
    messages = [{"role": "user", "content": content}]
    messages += [{"role": t["role"], "content": t["text"]} for t in turns[1:]]
    params = {
        "model": model.model_id,
        "max_tokens": MAX_TOKENS,
        "system": SYSTEM,
        "messages": messages,
        "output_config": {"effort": "medium"},
        # the start of the exchange (record, images) is cached: follow-ups read it at a tenth of the price
        "cache_control": {"type": "ephemeral"},
    }
    if model.fallback:
        params["betas"] = [FALLBACK_BETA]
        params["fallbacks"] = "default"  # on a policy decline, the API re-runs the request on a fallback model
    try:
        response = make_client(key).beta.messages.create(**params)
    except anthropic.AuthenticationError as exc:
        raise AssistantError("Clé API refusée : la vérifier dans les Réglages.") from exc
    except anthropic.RateLimitError as exc:
        raise AssistantError("Trop de demandes pour l'instant : réessayer dans une minute.") from exc
    except anthropic.BadRequestError as exc:
        raise AssistantError(f"Demande refusée par l'API : {exc.message}") from exc
    except anthropic.APIStatusError as exc:
        raise AssistantError(f"Erreur du service ({exc.status_code}) : réessayer plus tard.") from exc
    except anthropic.APIConnectionError as exc:
        raise AssistantError("Pas de réseau ou service injoignable : réessayer plus tard.") from exc
    if response.stop_reason == "refusal":
        category = getattr(response.stop_details, "category", None) if response.stop_details else None
        raise AssistantError(
            f"Le modèle a refusé de répondre ({category or 'sans précision'}). Reformuler la question."
        )
    text = "\n\n".join(b.text for b in response.content if b.type == "text").strip()
    if response.stop_reason == "max_tokens":
        text += "\n\n*(réponse coupée : trop longue)*"
    usage = response.usage
    cost = Cost(
        model,
        usage.input_tokens,
        usage.output_tokens,
        getattr(usage, "cache_read_input_tokens", 0) or 0,
        getattr(usage, "cache_creation_input_tokens", 0) or 0,
    )
    served = next((m.label for m in MODELS.values() if m.model_id == response.model), response.model)
    return Answer(text, cost, served)


# ------------------------------------------------------------------------------------------------ conversation


def conversation_path(vroot: Path, slug: str) -> Path:
    return vroot / workshop.CARNET / slug / "assistant.json"


def load_conversation(vroot: Path, slug: str, entry: workshop.Entry | None = None) -> dict | None:
    """The exchange kept with the record: model, images sent, turns (role, text, date, model label, cost).

    With no kept exchange yet, the advice saved in the record (if any) stands for it, unless the user asked for a new
    conversation (an empty kept exchange)."""
    path = conversation_path(vroot, slug)
    if not path.exists():
        return conversation_from_record(entry) if entry is not None else None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not data.get("turns"):
        return None
    return data


def save_conversation(vroot: Path, slug: str, data: dict) -> None:
    workshop.write_atomic(conversation_path(vroot, slug), json.dumps(data, ensure_ascii=False, indent=1))


def clear_conversation(vroot: Path, slug: str) -> None:
    """A new conversation: an empty exchange is kept, so the advice saved in the record is not taken up again."""
    save_conversation(vroot, slug, {"turns": []})


def record_turns(conversation: dict, question: str, answer: Answer) -> None:
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    conversation["turns"] += [
        {"role": "user", "text": question, "date": stamp},
        {"role": "assistant", "text": answer.text, "date": stamp, "model": answer.served_by, "usd": answer.cost.usd},
    ]


def conversation_chars(conversation: dict) -> int:
    return sum(len(t["text"]) for t in conversation["turns"])


def save_answer(vroot: Path, entry: workshop.Entry, text: str, alias: str, usd: float, question: str = "") -> None:
    model = MODELS.get(alias, MODELS[DEFAULT_MODEL])
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    block = (
        f"\n\n## Conseils de l'assistant — {model.label}, {stamp}\n\n"
        f"> Réponse d'un modèle d'IA (coût {usd:.4f} $) : à confronter au manuel avant d'agir.\n\n"
        + (f"> **Question :** {' '.join(question.split())}\n\n" if question.strip() else "")
        + f"{text.strip()}\n"
    )
    entry.texte = entry.texte.rstrip() + block
    workshop.save(vroot, entry)
