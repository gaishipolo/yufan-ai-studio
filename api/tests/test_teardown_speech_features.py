"""话术特征：句子切分、句式、是否提问、价格数字、情绪词。"""

from __future__ import annotations

from modules.teardown.speech_features import (
    EMOTION_LEXICON,
    extract_speech_features,
    has_price,
    is_question,
    sentence_feature,
    sentence_type,
    split_sentences,
    summarize_features,
)


def test_split_sentences_keeps_terminal_punctuation() -> None:
    parts = split_sentences("姐妹们看过来！这件内衣真的舒服吗？我来说说。")
    assert parts == ["姐妹们看过来！", "这件内衣真的舒服吗？", "我来说说。"]
    assert split_sentences("") == []
    assert split_sentences("。。。") == []


def test_question_detection_by_punctuation_and_words() -> None:
    assert is_question("这件好不好？") is True
    assert is_question("为什么一定要穿它") is True
    assert is_question("姐妹们看过来。") is False
    # 切句保留句末标点：剥掉标点后仍要认出句末语气词
    assert is_question("这件舒服吗。") is True
    assert is_question("可以吗，") is True
    assert is_question("我们女人呢挑内衣。") is False


def test_price_detection() -> None:
    assert has_price("今天只要99元") is True
    assert has_price("到手价¥59") is True
    assert has_price("买一送一") is True
    assert has_price("穿着很舒服") is False


def test_sentence_type_priority() -> None:
    assert sentence_type("这件舒服吗？") == "question"
    assert sentence_type("太舒服了！") == "exclamation"
    assert sentence_type("赶紧点个关注") == "imperative"
    assert sentence_type("这件采用无钢圈设计。") == "statement"
    assert sentence_type("这件舒服吗。") == "question"


def test_emotion_words_from_lexicon() -> None:
    feature = sentence_feature(1, 0, "真的绝了，赶紧拍，今天只要99元！")
    assert "真的" in feature.emotion_words
    assert "绝了" in feature.emotion_words
    assert "赶紧" in feature.emotion_words
    assert feature.has_price is True
    assert feature.sentence_type == "exclamation"
    assert all(w in feature.emotion_words for w in EMOTION_LEXICON["强断言"] if w in feature.text)


def test_extract_from_report_result_builds_sentence_features() -> None:
    result = {
        "shots": [
            {"index": 1, "transcript_zh": "姐妹们有没有下垂的烦恼？"},
            {"index": 2, "transcript_zh": "今天只要99元，赶紧下单！"},
            {"index": 3, "transcript_zh": ""},
        ]
    }
    features = extract_speech_features(result)
    assert [f.sentence_index for f in features] == [0, 1]
    assert features[0].shot_index == 1 and features[0].is_question is True
    assert features[1].shot_index == 2 and features[1].has_price is True
    assert extract_speech_features(None) == []


def test_summarize_features_aggregates_to_item_level() -> None:
    result = {
        "shots": [
            {"index": 1, "transcript_zh": "姐妹们有没有下垂的烦恼？"},
            {"index": 2, "transcript_zh": "今天只要99元，赶紧下单！"},
        ]
    }
    summary = summarize_features(extract_speech_features(result))
    assert summary["sentences"] == 2
    assert summary["questions"] == 1
    assert summary["price_sentences"] == 1
    assert summary["first_sentence"] == "姐妹们有没有下垂的烦恼？"
    assert summary["first_sentence_type"] == "question"
    assert "赶紧" in summary["emotion_words"]
