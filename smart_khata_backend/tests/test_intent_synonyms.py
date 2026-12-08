"""Punjabi, regional and English words share the intent model's vocabulary (Dec 2026)."""
import pytest

from app.services.intent_model import normalise


def glosses(text: str) -> list:
    out = normalise(text)
    return out.split(" | ", 1)[1].split() if " | " in out else []


@pytest.mark.parametrize("text, word", [
    ("ajj kinni vikri hoi", "sale"),          # Punjabi: how much was sold today
    ("ajj kinni vikri hoi", "kitna"),
    ("anday ka bhaao kya hai", "rate"),        # bhaao = price
    ("give Rizwan his wages", "tankhwah"),
    ("ring Fatima for me", "call"),
    ("Ali ko yaad dilao ke paise de", "reminder"),
    ("khareedari ki list banao", "mangwana"),
    ("Tariq ne 1500 de ditte ne", "diye"),
    ("اس مہینے کی کمائی بتاؤ", "munafa"),
])
def test_a_regional_word_is_glossed_to_the_common_word(text, word):
    assert word in glosses(text)


@pytest.mark.parametrize("text", ["paanch sau kaat ke", "three packets", "تین ہزار دیا"])
def test_a_spoken_number_reads_like_a_digit(text):
    assert "0" in glosses(text)


def test_do_is_not_read_as_a_number_because_it_also_means_give():
    assert "0" not in glosses("Ali ko cheeni de do")
    assert "0" not in glosses("علی کو چینی دو")
