"""Derive an immutable word and sentence contract from requested duration."""
import math

DEFAULT_VOICE_RATE = '+20%'
CALIBRATED_SENTENCES_PER_MINUTE = 13.5
CALIBRATED_RATE_FACTOR = 1.2
WORDS_PER_SENTENCE = 20
BUDGET_VERSION = 3
MIN_RECAP_LENGTH_RATIO = 0.80


def enforce_minimum_narration_time(options, durations):
    budget = options.get('narration_budget') or {}
    if not options.get('enforce_recap_duration') or not budget.get('target_minutes'):
        return
    target = float(budget['target_minutes'])
    actual = sum(durations) / 60
    if actual < target * MIN_RECAP_LENGTH_RATIO:
        raise ValueError(f'Lời đọc chỉ dài {actual:.2f}/{target:g} phút. '
                         'Cần bổ sung lời kể hoặc điều chỉnh tốc độ đọc trước khi xuất.')


def normalize_voice_rate(value=DEFAULT_VOICE_RATE):
    try:
        rate = int(str(value).strip().removesuffix('%'))
    except (ValueError, TypeError):
        raise ValueError('Tốc độ đọc phải là số phần trăm nguyên, ví dụ +20%.')
    if not -50 <= rate <= 100:
        raise ValueError('Tốc độ đọc phải nằm trong khoảng -50% đến +100%.')
    return f'{rate:+d}%'


def sentences_per_minute(voice_rate=DEFAULT_VOICE_RATE):
    rate = int(normalize_voice_rate(voice_rate)[:-1])
    return CALIBRATED_SENTENCES_PER_MINUTE * (1 + rate / 100) / CALIBRATED_RATE_FACTOR


def narration_budget(minutes, voice_rate=DEFAULT_VOICE_RATE, *, quota_voice_rate=None,
                     seconds_per_sentence=None):
    minutes = float(minutes)
    if not math.isfinite(minutes) or minutes <= 0:
        raise ValueError('Số phút recap phải là số dương hữu hạn.')
    rate = normalize_voice_rate(voice_rate)
    coefficient = (60 / seconds_per_sentence if seconds_per_sentence is not None
                   else sentences_per_minute(quota_voice_rate or rate))
    raw_words = minutes * coefficient * WORDS_PER_SENTENCE
    # Words are the source of truth.  Sentence count is derived once from that
    # word target and must not be reduced later by evidence/planning stages.
    count = max(3, math.floor(raw_words / WORDS_PER_SENTENCE + .5))
    return {'version': BUDGET_VERSION, 'target_minutes': minutes, 'voice_rate': rate,
            'sentences_per_minute': coefficient, 'target_sentence_count': count,
            'target_words': count * WORDS_PER_SENTENCE, 'estimated': True}


def measured_narration_timing(count, durations, voice_rate, budget=None):
    seconds = sum(max(0.0, float(value)) for value in durations)
    rate = normalize_voice_rate(voice_rate)
    minutes = seconds / 60
    measured = count / minutes if minutes > 0 else 0.0
    return {'actual_sentences': count, 'actual_seconds': round(seconds, 3),
            'actual_minutes': round(minutes, 3), 'voice_rate': rate,
            'target_minutes': (budget or {}).get('target_minutes'),
            'target_sentence_count': (budget or {}).get('target_sentence_count'),
            'measured_sentences_per_minute': round(measured, 4),
            'equivalent_sentences_per_minute_at_20': round(
                measured * CALIBRATED_RATE_FACTOR / (1 + int(rate[:-1]) / 100), 4)}
