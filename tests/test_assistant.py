"""The repair assistant: a Claude model reads the repair record (text, vehicle identity, chosen images) and answers
with advice that can be saved into the record. The API is never called for real: the client is replaced."""

import io
import json
import tomllib
from types import SimpleNamespace

import pytest

from garage import assistant

SLUG = "2026-11-28-turbo-qui-siffle"


def real_png() -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (40, 30), "white").save(out, format="PNG")
    return out.getvalue()


PNG = real_png()


class FakeMessages:
    def __init__(self, answer="## Étapes\n1. Vérifier la durite.", stop="end_turn", fail=None):
        self.answer, self.stop, self.fail, self.calls = answer, stop, fail, []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.fail:
            raise self.fail
        return SimpleNamespace(
            stop_reason=self.stop,
            stop_details=SimpleNamespace(category="cyber", explanation="x") if self.stop == "refusal" else None,
            content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=self.answer)],
            usage=SimpleNamespace(input_tokens=3000, output_tokens=800),
            model=kwargs["model"],
        )


@pytest.fixture
def fake(monkeypatch):
    messages = FakeMessages()
    monkeypatch.setattr(assistant, "make_client", lambda key: SimpleNamespace(beta=SimpleNamespace(messages=messages)))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    return messages


@pytest.fixture
def entry(client, garage):
    client.post(
        "/v/HDJ100/journal",
        data={"titre": "Turbo qui siffle", "type": "réparation", "date": "2026-11-28", "km": "245000"},
    )
    client.post(f"/v/HDJ100/journal/{SLUG}/photo", files={"photo": ("durite.png", io.BytesIO(PNG), "image/png")})
    (garage / "HDJ100" / "vehicule.toml").write_text(
        'nom = "Land Cruiser"\nmotorisation = "1HD-FTE"\npossede = true\n', encoding="utf-8"
    )
    return garage / "HDJ100" / "_vehicule" / "carnet" / SLUG


def test_estimate_grows_with_text_images_and_model():
    small = assistant.estimate("haiku", 3000, 0)
    with_images = assistant.estimate("haiku", 3000, 2)
    assert with_images.usd > small.usd > 0
    assert assistant.estimate("opus", 3000, 2).usd > with_images.usd
    assert assistant.MODELS["opus"].model_id == "claude-opus-5-5"


def test_assistant_page_shows_models_prices_and_the_record_images(client, entry, fake):
    html = client.get(f"/v/HDJ100/journal/{SLUG}/assistant").text
    for label in ("Claude Haiku 5.5", "Claude Sonnet 5.5", "Claude Opus 5.5", "Claude Fable 5.2"):
        assert label in html
    assert "console.anthropic.com" in html
    assert 'name="images" value="images/durite.png"' in html
    assert "Estimation" in html
    assert "Question envoyée à" in html and "ne pas recliquer" in html  # feedback while the model answers


def test_asking_requires_the_confirmed_ceiling(client, entry, fake):
    res = client.post(
        f"/v/HDJ100/journal/{SLUG}/assistant",
        data={"modele": "opus", "question": "Que vérifier ?", "plafond": "0.0001"},
    )
    assert res.status_code == 400 and "plafond" in res.text.lower()
    assert fake.calls == []


def test_ask_sends_the_record_identity_and_images_then_offers_to_save(client, entry, fake):
    res = client.post(
        f"/v/HDJ100/journal/{SLUG}/assistant",
        data={"modele": "opus", "question": "Que vérifier ?", "images": ["images/durite.png"], "plafond": "1"},
    )
    assert res.status_code == 200
    call = fake.calls[0]
    assert call["model"] == "claude-opus-5-5"
    assert call["fallbacks"] == "default" and "server-side-fallback-2026-07-01" in call["betas"]
    content = call["messages"][0]["content"]
    assert content[0]["type"] == "image" and content[0]["source"]["media_type"] == "image/png"
    text = content[-1]["text"]
    assert "Turbo qui siffle" in text and "1HD-FTE" in text and "Que vérifier ?" in text
    assert "à vérifier dans le manuel" in call["system"]  # never invent values
    assert "Vérifier la durite" in res.text and "Enregistrer dans la fiche" in res.text
    assert "0,0" in res.text or "$" in res.text  # the real cost is shown


def test_haiku_has_no_server_fallback(client, entry, fake):
    client.post(f"/v/HDJ100/journal/{SLUG}/assistant", data={"modele": "haiku", "question": "?", "plafond": "1"})
    assert "fallbacks" not in fake.calls[0]


def test_save_the_answer_into_the_record(client, entry, fake):
    res = client.post(
        f"/v/HDJ100/journal/{SLUG}/assistant/enregistrer",
        data={"reponse": "## Étapes\n1. Vérifier la durite.", "modele": "opus", "cout": "0.028"},
    )
    assert res.status_code == 303
    text = (entry / "fiche.md").read_text(encoding="utf-8")
    assert "## Conseils de l'assistant" in text and "Claude Opus 5.5" in text and "Vérifier la durite" in text
    assert "## Symptôme" in text  # the existing text is kept
    meta = tomllib.loads(text.split("+++")[1])
    assert meta["titre"] == "Turbo qui siffle"


def test_a_refusal_or_an_api_error_is_reported(client, entry, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    refusing = FakeMessages(stop="refusal")
    monkeypatch.setattr(assistant, "make_client", lambda key: SimpleNamespace(beta=SimpleNamespace(messages=refusing)))
    res = client.post(f"/v/HDJ100/journal/{SLUG}/assistant", data={"modele": "opus", "question": "?", "plafond": "1"})
    assert "refusé" in res.text.lower()
    import anthropic

    broken = FakeMessages(fail=anthropic.APIConnectionError(request=None))
    monkeypatch.setattr(assistant, "make_client", lambda key: SimpleNamespace(beta=SimpleNamespace(messages=broken)))
    res = client.post(f"/v/HDJ100/journal/{SLUG}/assistant", data={"modele": "opus", "question": "?", "plafond": "1"})
    assert res.status_code == 502 and "réseau" in res.text.lower()


def test_without_key_the_page_says_where_to_put_one(client, entry, monkeypatch, tmp_path):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("GARAGE_SECRETS", str(tmp_path / "secrets.toml"))
    html = client.get(f"/v/HDJ100/journal/{SLUG}/assistant").text
    assert "clé" in html.lower() and "/reglages" in html
    res = client.post("/reglages/cle", data={"cle": "sk-ant-test-123"})
    assert res.status_code == 303
    secrets = tmp_path / "secrets.toml"
    assert "sk-ant-test-123" in secrets.read_text(encoding="utf-8")
    assert oct(secrets.stat().st_mode & 0o777) == "0o600"
    assert assistant.api_key() == "sk-ant-test-123"


def ask_first(client, **extra):
    return client.post(
        f"/v/HDJ100/journal/{SLUG}/assistant",
        data={"modele": "opus", "question": "Que vérifier ?", "images": ["images/durite.png"], "plafond": "1", **extra},
    )


def test_the_conversation_is_kept_with_the_record(client, entry, fake):
    ask_first(client)
    saved = json.loads((entry / "assistant.json").read_text(encoding="utf-8"))
    assert saved["model"] == "opus" and saved["images"] == ["images/durite.png"]
    assert [t["role"] for t in saved["turns"]] == ["user", "assistant"]
    assert saved["turns"][1]["text"].startswith("## Étapes")
    html = client.get(f"/v/HDJ100/journal/{SLUG}/assistant").text
    assert "Vérifier la durite" in html and "Répondre" in html  # the thread is shown again, with a reply box


def test_a_reply_sends_the_whole_exchange_to_the_same_model(client, entry, fake):
    ask_first(client)
    fake.answer = "Alors contrôler le relais du ventilateur."
    res = client.post(
        f"/v/HDJ100/journal/{SLUG}/assistant/suite", data={"message": "Le fusible est bon.", "plafond": "1"}
    )
    assert res.status_code == 200 and "relais du ventilateur" in res.text
    call = fake.calls[-1]
    assert call["model"] == "claude-opus-5-5"
    roles = [m["role"] for m in call["messages"]]
    assert roles == ["user", "assistant", "user"]
    assert call["messages"][0]["content"][0]["type"] == "image"  # the images stay in the first message
    assert call["messages"][1]["content"] == "## Étapes\n1. Vérifier la durite."
    assert call["messages"][2]["content"] == "Le fusible est bon."
    assert call["cache_control"] == {"type": "ephemeral"}  # the start of the exchange is cached on follow-ups
    turns = json.loads((entry / "assistant.json").read_text(encoding="utf-8"))["turns"]
    assert [t["role"] for t in turns] == ["user", "assistant", "user", "assistant"]


def test_a_reply_respects_the_ceiling_and_needs_a_conversation(client, entry, fake):
    assert (
        client.post(f"/v/HDJ100/journal/{SLUG}/assistant/suite", data={"message": "?", "plafond": "1"}).status_code
        == 400
    )
    ask_first(client)
    res = client.post(
        f"/v/HDJ100/journal/{SLUG}/assistant/suite", data={"message": "Et ensuite ?", "plafond": "0.00001"}
    )
    assert res.status_code == 400 and len(fake.calls) == 1


def test_a_new_conversation_starts_from_scratch(client, entry, fake):
    ask_first(client)
    assert client.post(f"/v/HDJ100/journal/{SLUG}/assistant/nouvelle").status_code == 303
    assert json.loads((entry / "assistant.json").read_text(encoding="utf-8"))["turns"] == []
    assert "Répondre" not in client.get(f"/v/HDJ100/journal/{SLUG}/assistant").text


def test_saving_a_follow_up_keeps_its_question(client, entry, fake):
    res = client.post(
        f"/v/HDJ100/journal/{SLUG}/assistant/enregistrer",
        data={"reponse": "Contrôler le relais.", "question": "Le fusible est bon.", "modele": "opus", "cout": "0.01"},
    )
    assert res.status_code == 303
    text = (entry / "fiche.md").read_text(encoding="utf-8")
    assert "> **Question :** Le fusible est bon." in text and "Contrôler le relais." in text


SAVED = """## Symptôme

Pas de chauffage.

## Conseils de l'assistant — Claude Opus 5.5, 2026-11-28 12:32

> Réponse d'un modèle d'IA (coût 0.0700 $) : à confronter au manuel avant d'agir.

## Hypothèses

1. Servomoteur de mélange bloqué.
"""


def test_a_reply_can_follow_advice_saved_in_the_record(client, entry, fake):
    fiche = entry / "fiche.md"
    head = fiche.read_text(encoding="utf-8").split("+++")
    fiche.write_text("+++" + head[1] + "+++\n" + SAVED, encoding="utf-8")
    html = client.get(f"/v/HDJ100/journal/{SLUG}/assistant").text
    assert "Répondre" in html and "Servomoteur de mélange bloqué" in html  # saved advice shown as the exchange
    res = client.post(
        f"/v/HDJ100/journal/{SLUG}/assistant/suite", data={"message": "Lequel des deux servomoteurs ?", "plafond": "1"}
    )
    assert res.status_code == 200
    call = fake.calls[-1]
    assert call["model"] == "claude-opus-5-5"
    assert [m["role"] for m in call["messages"]] == ["user", "assistant", "user"]
    assert "Servomoteur de mélange bloqué" in call["messages"][1]["content"]
    first = call["messages"][0]["content"][-1]["text"]
    assert "Pas de chauffage" in first and "Conseils de l'assistant" not in first  # not sent twice
    assert (entry / "assistant.json").is_file()  # from now on the exchange is kept
