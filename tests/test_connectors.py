import pytest

from app.connectors import ChannelError, OutboundMessage, get_transport


def test_empty_recipient_rejected():
    with pytest.raises(ChannelError):
        OutboundMessage(to="", text="hi").validate()


def test_empty_body_rejected():
    with pytest.raises(ChannelError):
        OutboundMessage(to="+919811012345", text="  ").validate()


def test_long_body_rejected():
    with pytest.raises(ChannelError):
        OutboundMessage(to="+919811012345", text="x" * 4001).validate()


def test_unknown_channel_rejected():
    with pytest.raises(ChannelError):
        get_transport("carrier-pigeon")


def test_unconfigured_channel_refuses(monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    telegram = get_transport("telegram")
    assert telegram.configured() is False
    with pytest.raises(ChannelError):
        telegram.send(OutboundMessage(to="123", text="hello"))


def test_email_needs_subject(monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_USER", "u")
    monkeypatch.setenv("SMTP_PASSWORD", "p")
    monkeypatch.setenv("SMTP_FROM", "a@example.com")
    with pytest.raises(ChannelError):
        get_transport("email").send(OutboundMessage(to="b@example.com", text="hi"))
