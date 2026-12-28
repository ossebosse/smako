"""The privacy page and the beta terms: what they promise and how they are reached."""

from __future__ import annotations

from pathlib import Path

STATIC = Path(__file__).parents[1] / "app" / "static"


def test_privacy_and_beta_terms_are_factual_and_linked() -> None:
    account = (STATIC / "next" / "mine.js").read_text(encoding="utf-8")
    privacy = (STATIC / "privacy.html").read_text(encoding="utf-8")
    terms = (STATIC / "beta-terms.html").read_text(encoding="utf-8")

    assert 'href: "/static/privacy.html"' in account and 'href: "/static/beta-terms.html"' in account
    for name in "bcd":
        assert "N.aboutLinks()" in (STATIC / "next" / f"{name}.js").read_text(encoding="utf-8"), name
    assert "Ingen exakt plats" in privacy
    assert "Inga lösenord till butiker" in privacy
    assert "högst 180 dagar" in privacy
    assert "raderas som standard direkt efter bearbetningen" in privacy
    assert "IP-adresser eller frågesträngar" in privacy
    assert "Policy-TODO" not in privacy
    assert "tidsgräns för automatisk radering" in privacy
    assert "ännu inte fastställd" in privacy
    assert 'id="privacy-erasure-form"' in privacy
    assert 'src="/static/privacy.js"' in privacy
    assert "Radera mina uppgifter" in privacy
    assert "högst 14 dagar" in privacy
    assert "raderingar tillämpas manuellt innan tjänsten öppnas igen" in privacy
    assert "Ansvarig: Smako (tills vidare)" in privacy
    assert "[kontaktuppgifter kommer]" in privacy
    assert "Kontrollera alltid slutpriset" in terms
    assert "Online-sortiment är inte en garanti" in terms
    assert "Juridisk TODO" not in terms
    assert 'href="/static/privacy.html#policy-contact"' in terms


def test_privacy_erasure_is_confirmed_same_origin_and_clears_local_data_after_success() -> None:
    privacy = (STATIC / "privacy.html").read_text(encoding="utf-8")
    script = (STATIC / "privacy.js").read_text(encoding="utf-8")

    assert "<script>" not in privacy
    assert 'id="privacy-erasure-confirm"' in privacy
    assert "window.confirm" in script
    assert 'fetch("/api/privacy/erase"' in script
    assert 'credentials: "same-origin"' in script
    assert 'window.localStorage.getItem("grocery-anonymous-session-id")' not in script
    assert "window.localStorage.getItem(anonymousSessionStorageKey)" in script
    assert "if (!response.ok)" in script
    assert script.index("if (!response.ok)") < script.index("window.localStorage.clear()")
