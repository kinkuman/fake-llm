"""fake-llm に「耳」と「心」を与える JEV 風判定エンジン。

NexteraBERTv2-JaEn-tiny の調整済みモデル(感情・攻撃性・意味検索)を
LLM なしのローカル判定部品としてまとめたもの。
torch やモデルが無い環境では大人しく無効になり、従来動作のまま動く。
"""

import random

MODEL_BASE = "RikkaBotan/NexteraBERTv2-JaEn-tiny"
EMOTION_MODEL = MODEL_BASE + "-wrime"
AGGRESSION_MODEL = MODEL_BASE + "-toxicity"
SEARCH_MODEL = MODEL_BASE + "-msmarco-ja"

# 調整済みモデルの config にはラベル名が入っていないため、
# 起動時にプローブ文を1発流して LABEL_0/1 の向きを確かめる。
EMOTION_PROBE_POSITIVE = "今日一番の最高な日だった！本当に嬉しい！"
EMOTION_PROBE_NEGATIVE = "最悪だ…もう何もかも嫌になってしまう"
AGGRESSION_PROBE_AGGRESSIVE = "このクソ野郎、さっさと死んじまえよ"
AGGRESSION_PROBE_CALM = "ありがとう、すごく助かったよ"

# 判定結果を pattern.tsv の手書き mood_delta と同じ目盛へ写す表。
MOOD_DELTA_AGGRESSIVE = -2
MOOD_DELTA_POSITIVE = 2
MOOD_DELTA_NEGATIVE = -1

# 意味一致が「聞こえた」とみなす下限と、そこから選ぶ候補数。
SEMANTIC_MATCH_THRESHOLD = 0.55
SEMANTIC_TOP_K = 3


class JudgmentEngine:
    """喋らない小型判定モデル3個の束。

    heavy な import は必要になるまで遅延させる。torch 未インストールや
    モデル未取得の環境では available() が False を返し、全メソッドが None
    を返すので、fake-llm 本家の挙動はそのまま保たれる。
    """

    def __init__(self):
        """モデルをまだ読まずに、失敗記録だけ持って待つ。"""
        self._classifiers = None
        self._search = None
        self._failed = False
        self._emotion_positive = None
        self._aggression_aggressive = None

    def available(self):
        """判定エンジンが使えるか。初回だけ実際にロードして結果を憶える。"""
        if self._failed:
            return False
        if self._classifiers is None:
            try:
                self._load()
            except Exception:
                self._failed = True
                return False
        return True

    def _load(self):
        """3モデルを読む。ラベルの向きはプローブ文で較正する。"""
        import torch
        from sentence_transformers import SentenceTransformer
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        classifiers = {}
        for repo in (EMOTION_MODEL, AGGRESSION_MODEL):
            tokenizer = AutoTokenizer.from_pretrained(repo, trust_remote_code=True)
            model = AutoModelForSequenceClassification.from_pretrained(
                repo, trust_remote_code=True).eval()
            classifiers[repo] = (tokenizer, model)
        self._classifiers = classifiers
        self._emotion_positive = self._classify(EMOTION_MODEL, EMOTION_PROBE_POSITIVE)
        self._aggression_aggressive = self._classify(
            AGGRESSION_MODEL, AGGRESSION_PROBE_AGGRESSIVE)
        self._search = SentenceTransformer(SEARCH_MODEL, trust_remote_code=True)

    def _classify(self, repo, text):
        """2クラス分類モデルを1文流してクラス index を返す。"""
        import torch

        tokenizer, model = self._classifiers[repo]
        with torch.no_grad():
            logits = model(**tokenizer(text, return_tensors="pt")).logits[0]
        return int(logits.argmax(-1))

    def mood_delta(self, text):
        """発話の感情と攻撃性から mood の変化量を測る。

        攻撃的が感情より優先される。エンジンが使えない時は None。
        """
        if not self.available():
            return None
        aggressive = self._classify(AGGRESSION_MODEL, text) == self._aggression_aggressive
        if aggressive:
            return MOOD_DELTA_AGGRESSIVE
        positive = self._classify(EMOTION_MODEL, text) == self._emotion_positive
        return MOOD_DELTA_POSITIVE if positive else MOOD_DELTA_NEGATIVE

    def _encode(self, texts):
        """文一覧を正規化済み埋め込みベクトルの列にする。"""
        import numpy as np

        vectors = self._search.encode(list(texts), normalize_embeddings=True)
        return np.asarray(vectors)

    def rank(self, query, candidates):
        """候補文を query との意味的近さ順に並べ直す。

        返すのは (候補文, スコア) の列。エンジン不可なら None。
        """
        if not self.available() or not candidates:
            return None
        vectors = self._encode([query] + list(candidates))
        scores = vectors[1:] @ vectors[0]
        order = sorted(range(len(candidates)), key=lambda i: -float(scores[i]))
        return [(candidates[i], float(scores[i])) for i in order]

    def pick_response(self, text, phrases):
        """返答候補から意味的に合う1つ選ぶ。聞こえなければ None。

        上位候補からランダム選択を残し、Markov や template の
        ぐらつきと同じ性質の揺れを返答選びにも保つ。
        """
        ranked = self.rank(text, phrases)
        if ranked is None:
            return None
        strong = [phrase for phrase, score in ranked if score >= SEMANTIC_MATCH_THRESHOLD]
        if not strong:
            return None
        return random.choice(strong[:SEMANTIC_TOP_K])
