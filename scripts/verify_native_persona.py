"""Compare native per-turn persona resolution and text with the Python oracle."""

import argparse
from dataclasses import asdict
import itertools
import json
from pathlib import Path
import random
import subprocess

from brain.message import Message
from brain.persona import resolve, render


def cases():
    messages = [
        "", "hello", "cậu xem giúp tớ", "bro cái này lỗi rồi", "tao thấy mày sai rồi",
        "đừng gọi tớ là bro, gọi tớ là cậu", "don't call me bro", 'call me "boss"',
        "đừng gọi bro. call me bạn", "mệt quá, traceback", "nghiêm túc error",
        "BROOO NÓ CHẠY RỒI", "OK", "TTS", "build class này", "classical",
        "hello ```python", "bạn cậu bro", "tôi cần query",
        "đừng kêu tôi là “bro”", "gọi tôi là bro, đừng gọi tớ là bro",
        "call  me friend", "call me friend, call me boss",
        "đừng kêu anh là ông", "call me tôi", "ⅠⅡⅢ", "İıſK", "²³ABC",
        "tơ\u0301", "cậu\x1cơi", "code\nERROR", "xong rồi, mệt",
        "gọi\x1ctớ là bro", "đừng gọi\x1fbro", "gọi tôı là cậu",
        "Kêu tôi là bro", "đừng gọi tôi là bro\x1c", "gọi tôi là bro\x1fcậu",
    ]
    histories = [
        [], [Message("assistant", "tớ đang xem")],
        [Message("user", "bro sửa giúp"), Message("assistant", "không thấy")],
        [Message("user", "đừng gọi tớ là bro"), Message("assistant", "tui hiểu")],
        [Message("user", "call me boss"), Message("assistant", "mình xem rồi")],
        [Message("user", "bro"), Message("assistant", "tớ hiểu"), Message("user", "hello")],
    ]
    inputs = [(history, text) for history, text in itertools.product(histories, messages)]
    rng = random.Random(607)
    for _ in range(500):
        history = [Message(rng.choice(["user", "assistant", "system"]), rng.choice(messages))
                   for _ in range(rng.randrange(8))]
        inputs.append((history, " ".join(rng.choices(messages, k=rng.randrange(1, 4)))))
    return inputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("persona_binary", type=Path)
    args = parser.parse_args()
    inputs = cases()
    payload = "".join(json.dumps({"history": [asdict(m) for m in history], "text": text},
                                ensure_ascii=False) + "\n" for history, text in inputs)
    result = subprocess.run([str(args.persona_binary.resolve(strict=True))], input=payload,
                            capture_output=True, text=True, encoding="utf-8", timeout=30, check=True)
    outputs = result.stdout.splitlines()
    assert len(outputs) == len(inputs)
    for index, ((history, text), line) in enumerate(zip(inputs, outputs)):
        expected = resolve(history, text)
        actual = json.loads(line)
        expected_state = json.loads(json.dumps(asdict(expected)))
        assert actual["state"] == expected_state, (index, text, actual["state"], expected_state)
        assert actual["prompt"] == render(expected), (index, text)
    print(json.dumps({"persona_cases": len(inputs), "state_and_prompt_match": True}))


if __name__ == "__main__":
    main()
