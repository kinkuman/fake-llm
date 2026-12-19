"""JEV 風判定エンジン(semantic.py)のテスト。

torch と NexteraBERTv2 tiny モデルが揃っている環境でのみ実モデルを流す。
無い環境では「import できる」「エンジンが大人しく無効化する」までを検証する。
"""

import random

import pytest

from fake_llm.bot import Emotion, FakeLLM, PatternRule
from fake_llm.semantic import JudgmentEngine


def test_import_without_torch():
    """torch が無くても fake_llm は import できる(heavy な読み込みは遅延)。"""
    assert JudgmentEngine is not None


def test_engine_degrades_quietly(tmp_path):
    """モデルが無い環境では judgment=True でも従来動作のまま動く。"""
    engine = JudgmentEngine()
    if not engine.available():
        assert engine.mood_delta("anything") is None
        assert engine.rank("query", ["a", "b"]) is None
        bot = FakeLLM(data_dir=None, state_file=tmp_path / "state.json", judgment=True)
        reply = bot.reply([{"role": "user", "content": "こんにちは"}])
        assert isinstance(reply, str) and reply


def test_emotion_engine_fallback_only_for_unheard_text():
    """pattern が聞こえた発話では engine を呼ばないこと。"""
    calls = []

    class SpyEngine:
        def mood_delta(self, text):
            calls.append(text)
            return -2

    emotion = Emotion()
    rule = PatternRule("こんにちは", "やあ", mood_delta=3)
    emotion.update("こんにちは", [rule], engine=SpyEngine())
    assert calls == []
    assert emotion.mood == pytest.approx(2.5)  # +3 してから 0.5 中立へ戻る
    emotion.update("てめえどこに鍵隠した", [rule], engine=SpyEngine())
    assert calls == ["てめえどこに鍵隠した"]


@pytest.mark.skipif(not JudgmentEngine().available(), reason="torch/models not installed")
def test_mood_delta_measures_real_utterance():
    """実モデルで感情と攻撃性の測定が mood_delta に写ることを確認する。

    「てめえ、どこに鍵を隠しやがった」が見逃され攻撃的にならないのは
    本物の弱点なので、ここに期待値を書かない。
    """
    engine = JudgmentEngine()
    assert engine.mood_delta("今日一番の最高な日だった！本当に嬉しい！") == 2
    assert engine.mood_delta("リンが見つからない…ちょっと寂しいな") == -1
    assert engine.mood_delta("このクソ野郎、さっさと死んじまえよ") == -2


@pytest.mark.skipif(not JudgmentEngine().available(), reason="torch/models not installed")
def test_semantic_hearing_finds_unheard_pattern():
    """正規表現に1つも一致しない言い回しが意味一致で拾えることを確認する。"""
    random.seed(7)
    bot = FakeLLM(judgment=True, state_file="/tmp/pytest-fake-llm-judgment-state.json")
    rule = PatternRule(r"^かぎ$", "鍵は石灯籠の下ニャ")
    reply = bot._pattern_response("どこに鍵を隠しやがった", [rule])
    assert reply == "鍵は石灯籠の下ニャ"
    miss = bot._pattern_response("今日の夕飯はカレーにしよう", [rule])
    assert miss is None
